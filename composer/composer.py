#!/usr/bin/env python3
"""ArcForge Composer -- a local visual editor for assets built from the library.

  python3 composer/composer.py [--root /path/to/arcforge] [--port 8765]

Opens a page where you pick an archetype, add recipes (building blocks),
change colours / sizes / parameters, and see the real render from
build/arcforge. The asset JSON is the state: every control edits it, the
preview and the JSON update together, diagnostics come with one-click fixes.
`Open` loads an existing asset document from the arcforge root or
./composer_out/; `Save` writes a new file into ./composer_out/.

Python standard library only. Binds to 127.0.0.1. Read-only on the repo:
renders go to a temp dir, Open/Save are confined to the arcforge root and
./composer_out/, and state-changing endpoints reject a cross-origin
`Origin` so a page you have open cannot drive this server.

See composer/README.md for the security model and what it deliberately
does not do.
"""
import argparse, base64, json, os, re, subprocess, sys, tempfile, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = None
BIN = None
ROOTS = []          # realpath roots Open is allowed to read (set in main)
PORT = 8765
CACHE = {}
MAX_BODY = 1 << 20
SAFE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def run(args, timeout=60):
    p = subprocess.run([BIN] + args, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def cli_json(args):
    rc, out, err = run(args)
    try:
        return json.loads(out)
    except Exception:
        raise RuntimeError("arcforge %s failed (rc=%d): %s" % (" ".join(args), rc, err.strip()[:300]))


def registry():
    if "reg" in CACHE:
        return CACHE["reg"]
    archs = []
    for name in cli_json(["list", "archetypes"])["archetypes"]:
        d = cli_json(["describe", "archetype", name])
        anims = {}
        for k, v in (d.get("animations") or {}).items():
            anims[k] = {"fps": (v or {}).get("fps", 8) if isinstance(v, dict) else 8}
        archs.append({
            "name": name, "description": d.get("description", ""), "view": d.get("view", ""),
            "canvas": (d.get("canvas") or {}).get("default"), "params": d.get("params") or {},
            "size": d.get("size") or {}, "animations": anims,
            "proportions": sorted((d.get("proportions") or {}).keys()) if isinstance(d.get("proportions"), dict) else [],
        })
    recs = []
    for name in cli_json(["list", "recipes"])["recipes"]:
        d = cli_json(["describe", "recipe", name])
        recs.append({"name": name, "category": d.get("category", ""), "slot": d.get("slot", ""),
                     "description": d.get("description", ""), "applies_to": d.get("applies_to", []),
                     "requires_anchors": d.get("requires_anchors") or [],
                     "parameters": d.get("parameters") or {}})
    styles = {}
    for name in cli_json(["list", "styles"])["styles"]:
        try:
            d = cli_json(["describe", "style", name])
            styles[name] = sorted((d.get("ramps") or {}).keys())
        except Exception:
            styles[name] = []
    CACHE["reg"] = {"archetypes": archs, "recipes": recs, "styles": styles}
    return CACHE["reg"]


FRAME_RE = re.compile(r"^(.+)_(\d+)\.png$")


def within(path, root):
    """True when `path` (already a realpath) sits at or under `root`."""
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:                      # different drives / mixed rel
        return False


def safe_path(p):
    """Realpath of `p` inside an allowed root, else None.

    `p` may be absolute or relative to the arcforge root; everything is
    realpath'd first so symlinks and `..` cannot escape.  This is the
    only door Open uses.
    """
    if not p:
        return None
    ap = os.path.realpath(p if os.path.isabs(p) else os.path.join(ROOT, p))
    for r in ROOTS:
        if within(ap, r):
            return ap
    return None


def browse(d):
    """One directory listing: subdirectories and *.json files, dotfiles hidden."""
    ap = safe_path(d) if d else ROOT
    if ap is None or not os.path.isdir(ap):
        return {"error": "directory is outside the allowed roots"}
    dirs, files = [], []
    for n in sorted(os.listdir(ap)):
        if n.startswith("."):
            continue
        full = os.path.join(ap, n)
        if os.path.isdir(full):
            dirs.append(n)
        elif n.endswith(".json"):
            files.append(n)
    parent = None
    for r in ROOTS:                          # stop at the root, never above
        if ap != r and within(ap, r):
            parent = os.path.dirname(ap)
            break
    return {"dir": ap, "parent": parent, "dirs": dirs, "files": files}


def load_asset(p):
    """The asset document at `p`, or an {error: ...} dict."""
    ap = safe_path(p)
    if ap is None or not os.path.isfile(ap):
        return {"error": "file is outside the allowed roots, or missing"}
    if os.path.getsize(ap) > MAX_BODY:
        return {"error": "file is larger than %d bytes" % MAX_BODY}
    try:
        with open(ap) as f:
            doc = json.load(f)
    except Exception as e:
        return {"error": "not valid JSON: %s" % e}
    if not isinstance(doc, dict):
        return {"error": "expected a JSON object, got %s" % type(doc).__name__}
    return {"asset": doc, "path": ap}


def render(asset):
    asset = json.loads(json.dumps(asset))
    for k in ("custom", "extends", "variants"):      # no file access from the page
        asset.pop(k, None)
    asset.setdefault("asset", {})["id"] = "composer.preview"
    tmp = tempfile.mkdtemp(prefix="composer_")
    try:
        path = os.path.join(tmp, "a.json")
        with open(path, "w") as f:
            json.dump(asset, f)
        rc, out, err = run(["render", path, "--out", os.path.join(tmp, "o"), "--scale", "1"])
        try:
            report = json.loads(out)
        except Exception:
            report = {"status": "ERROR", "diagnostics": [{"code": "E_TOOL", "severity": "error", "path": "", "message": (err or out)[:300]}]}
        frames, size = {}, None
        d = os.path.join(tmp, "o", "composer.preview")
        if os.path.isdir(d):
            for fn in sorted(os.listdir(d)):
                m = FRAME_RE.match(fn)
                if fn == "base.png":
                    key, idx = "base", 0
                elif m and m.group(1) != "preview":
                    key, idx = m.group(1), int(m.group(2))
                else:
                    continue
                with open(os.path.join(d, fn), "rb") as f:
                    frames.setdefault(key, []).append((idx, base64.b64encode(f.read()).decode()))
            frames = {k: [b for _, b in sorted(v)] for k, v in frames.items()}
        # atlas.json: anchors resolved for this asset's size/params.  A
        # render that produced no frames has no atlas; a broken one must
        # not turn into a server error, so this is null, never a raise.
        atlas = None
        ap = os.path.join(d, "atlas.json")
        if os.path.isfile(ap):
            try:
                with open(ap) as f:
                    raw = json.load(f)
                if isinstance(raw, dict):
                    atlas = {"cell": raw.get("cell"),
                             "pivot": raw.get("pivot"),
                             "anchors": raw.get("anchors")}
                    if "hitboxes" in raw:
                        atlas["hitboxes"] = raw["hitboxes"]
            except Exception:
                atlas = None
        return {"report": report, "frames": frames, "atlas": atlas}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _ok_host(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _ok_origin(self):
        """Cross-origin guard for the state-changing endpoints.

        A browser attaches `Origin` to every POST, same-origin included,
        so an absent header means a non-browser client (curl, a test) --
        which has no same-origin policy to bypass in the first place.
        Anything present must be this server, or the request came from a
        page the user happens to have open.  `Origin: null` (sandboxed
        frame, file://) is not this server, so it is rejected too.
        """
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return origin in ("http://127.0.0.1:%d" % PORT,
                          "http://localhost:%d" % PORT)

    def _send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if not self._ok_host():
            return self._send(403, "{}")
        path = self.path.split("?")[0]
        if path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/api/registry":
            if "refresh=1" in self.path:
                CACHE.pop("reg", None)      # registry edited on disk
            try:
                return self._send(200, json.dumps(registry()))
            except Exception as e:
                return self._send(500, json.dumps({"error": str(e)}))
        self._send(404, "{}")

    def do_POST(self):
        if not self._ok_host():
            return self._send(403, "{}")
        if not self._ok_origin():
            return self._send(403, json.dumps(
                {"error": "cross-origin request refused"}))
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return self._send(413, json.dumps({"error": "too large"}))
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self._send(400, json.dumps({"error": "bad json"}))
        try:
            if self.path == "/api/render":
                return self._send(200, json.dumps(render(body["asset"])))
            if self.path == "/api/browse":
                return self._send(200, json.dumps(browse(body.get("dir"))))
            if self.path == "/api/load":
                return self._send(200, json.dumps(
                    load_asset(str(body.get("path", "")))))
            if self.path == "/api/save":
                name = str(body.get("name", ""))
                if not SAFE.match(name):
                    return self._send(400, json.dumps({"error": "name must be [A-Za-z0-9_.-], max 64"}))
                os.makedirs("composer_out", exist_ok=True)
                p = os.path.join("composer_out", name if name.endswith(".json") else name + ".json")
                with open(p, "w") as f:
                    json.dump(body["asset"], f, indent=1)
                return self._send(200, json.dumps({"saved": os.path.abspath(p)}))
        except Exception as e:
            return self._send(500, json.dumps({"error": str(e)}))
        self._send(404, "{}")


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>ArcForge Composer</title>
<style>
:root{--bg:#1d2030;--pn:#262a3f;--ln:#3a4060;--tx:#e6e8f2;--mu:#9aa1c0;--ac:#6aa8ff;--er:#ff6b6b}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--tx);font:13px system-ui,sans-serif;display:grid;grid-template-columns:300px 1fr 340px;height:100vh}
.col{overflow:auto;padding:10px;border-right:1px solid var(--ln)}.col:last-child{border:0;border-left:1px solid var(--ln)}
h3{margin:14px 0 6px;font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--mu)}h3:first-child{margin-top:0}
select,input[type=number],input[type=text],textarea,button{background:var(--pn);color:var(--tx);border:1px solid var(--ln);border-radius:4px;padding:4px 6px;font:inherit}
button{cursor:pointer}button:hover{border-color:var(--ac)}select{max-width:100%}
.row{display:flex;align-items:center;gap:6px;margin:4px 0}.row label{flex:0 0 110px;color:var(--mu);overflow:hidden;text-overflow:ellipsis}
.row input[type=range]{flex:1}.row .v{width:34px;text-align:right}
.rec{border:1px solid var(--ln);border-radius:4px;padding:5px 7px;margin:4px 0;background:var(--pn);display:flex;justify-content:space-between;gap:6px;align-items:center}
.rec small{color:var(--mu);display:block}.feat{border:1px solid var(--ln);border-radius:4px;margin:6px 0;padding:6px;background:var(--pn)}
.feat .hd{display:flex;justify-content:space-between;align-items:center;font-weight:600}
#stage{display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:100%;gap:10px}
#view{background:repeating-conic-gradient(#2c3150 0 25%,#232741 0 50%) 0 0/16px 16px;padding:24px;border-radius:6px;min-width:200px;min-height:200px;display:flex;align-items:center;justify-content:center}
#view img{image-rendering:pixelated}#strip{display:flex;gap:6px;flex-wrap:wrap;justify-content:center}
#strip img{image-rendering:pixelated;background:#2c3150;border-radius:3px;cursor:pointer;border:1px solid transparent}#strip img.on{border-color:var(--ac)}
.diag{border-left:3px solid var(--er);background:var(--pn);padding:5px 7px;margin:5px 0;border-radius:3px}.diag code{color:var(--er)}.diag small{color:var(--mu);display:block}
.ok{color:#7ddc8f}textarea{width:100%;height:240px;font:11px ui-monospace,monospace;resize:vertical}.bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin:6px 0}
.mut{color:var(--mu)}
.ovl{position:fixed;inset:0;background:rgba(10,12,20,.75);display:flex;align-items:center;justify-content:center;z-index:9}
.ovlbox{background:var(--pn);border:1px solid var(--ln);border-radius:6px;padding:14px;width:min(580px,92vw);max-height:82vh;overflow:auto}
.blk{display:block;width:100%;text-align:left;margin:2px 0}
#frame{position:relative;display:inline-block;line-height:0}
#ovl{position:absolute;inset:0;pointer-events:none}
.anc{position:absolute;width:12px;height:12px;padding:0;border:2px solid var(--ac);border-radius:50%;background:transparent;transform:translate(-50%,-50%);pointer-events:auto}
.anc.on{background:var(--ac)}.anc:hover{border-color:#fff}
.anc.hi{border-color:#ffd166;background:#ffd166;box-shadow:0 0 0 3px rgba(255,209,102,.35)}
.anc.sel{border-color:#fff;box-shadow:0 0 0 3px rgba(106,168,255,.45)}
.chip{padding:2px 8px;font-size:11px;border-radius:10px}
.chip.on{border-color:var(--ac);color:var(--ac)}
.chip.sel{background:var(--ac);color:#10131f;border-color:var(--ac)}
.chip.hi{border-color:#ffd166;color:#ffd166}
.feat.hi{border-color:var(--ac);box-shadow:0 0 0 1px var(--ac)}
#chips{display:flex;gap:5px;flex-wrap:wrap;justify-content:center;max-width:520px}
#apanel{width:100%;max-width:460px;border:1px solid var(--ln);border-radius:6px;background:var(--pn);padding:8px 10px}
#apanel h3{margin:0 0 6px}
#apanel .kv{display:flex;gap:8px;font-size:12px;margin:2px 0}
#apanel .kv span:first-child{flex:0 0 76px;color:var(--mu)}
#apanel .rec{margin:3px 0}
</style></head><body>
<div class="col" id="left"></div>
<div class="col" id="stage"><div class="bar" id="bar"></div><div id="view"></div><div id="strip"></div><div id="chips"></div><div id="apanel"></div><div id="status"></div></div>
<div class="col" id="right"></div>
<script>
const $=(s,e=document)=>e.querySelector(s);
const el=(t,a={},...k)=>{const e=document.createElement(t);for(const[x,v]of Object.entries(a)){if(x==='on')for(const[ev,fn]of Object.entries(v))e.addEventListener(ev,fn);else if(x==='class')e.className=v;else e[x]=v}for(const c of k.flat())if(c!=null)e.append(c.nodeType?c:document.createTextNode(c));return e};
let REG,S,ZOOM=6,ANIM='base',FR={},SEL=0,timer=null,reqId=0,debounce=null;
let ANCH=true,ATLAS=null,SELA=null,HOVA=[];   // anchors overlay: last render's atlas only
const arch=()=>REG.archetypes.find(a=>a.name===S.archetype.name);
function stylesFor(a){const need=[...new Set(Object.values(a.params||{}).filter(p=>p&&p.type==='ramp'&&p.allow).flatMap(p=>p.allow))];
 const ok=Object.keys(REG.styles).filter(n=>need.every(r=>(REG.styles[n]||[]).includes(r)));
 return ok.length?ok:Object.keys(REG.styles)}
function newAsset(name,style){const a=REG.archetypes.find(x=>x.name===name);const sized=Object.keys(a.size).length>0;
 const anims={};for(const k of Object.keys(a.animations)){const slot=['idle','walk','attack','hurt','death'].find(x=>k===x||k.startsWith(x+'_'));if(slot&&!anims[slot])anims[slot]={template:k}};
 const ok=stylesFor(a);const pack=ok.includes(style)?style:ok[0];
 return{arcforge:"2.0",asset:{id:"composer.preview",type:"character",version:"1.0.0",description:"composed in ArcForge Composer"},
 target:{profile:"arcade1-draft",canvas:sized||!a.canvas?{mode:"auto",margin:2,multiple_of:8,align:"pivot_bottom_center"}:a.canvas},
 style_pack:pack,archetype:{name},features:[],animations:anims}}
function clean(){ // what leaves the page: the same state, minus empty containers
 const c=JSON.parse(JSON.stringify(S)),e=o=>!!o&&typeof o==='object'&&!Object.keys(o).length;
 if(c.archetype){if(e(c.archetype.size))delete c.archetype.size;if(e(c.archetype.params))delete c.archetype.params}
 if(e(c.palette_swap))delete c.palette_swap;
 if(Array.isArray(c.features))for(const f of c.features)if(f&&e(f.params))delete f.params;
 return c}
function setP(obj,key,val,dflt){if(val===dflt||val===undefined)delete obj[key];else obj[key]=val}
function control(spec,cur,onChange){const d=spec.default;const v=cur===undefined?d:cur;const t=spec.type;
 if(t==='ramp'||t==='enum'){const opts=spec.allow||spec.values||[];return el('select',{on:{change:e=>{const o=opts.find(x=>String(x)===e.target.value);onChange(o,d)}}},opts.map(o=>el('option',{value:String(o),selected:o===v},String(o))))}
 if(t==='bool')return el('input',{type:'checkbox',checked:!!v,on:{change:e=>onChange(e.target.checked,d)}});
 if(t==='int'||t==='percent'||(spec.min!==undefined&&spec.max!==undefined)){const num=el('span',{class:'v'},String(v));
  const r=el('input',{type:'range',min:spec.min??0,max:spec.max??100,value:v,on:{input:e=>{num.textContent=e.target.value;onChange(parseInt(e.target.value),d)}}});return[r,num]}
 return el('span',{},String(v))}
function paramRows(specs,store,onAny){return Object.entries(specs||{}).map(([k,sp])=>el('div',{class:'row'},el('label',{title:k},k),control(sp,store[k],(val,d)=>{setP(store,k,val,d);onAny()})))}
function build(){ // structural UI
 const L=$('#left');L.replaceChildren();const a=arch();
 S.features=Array.isArray(S.features)?S.features:[];
 S.animations=S.animations||{};
 L.append(el('h3',{},'Archetype'),el('select',{on:{change:e=>{S=newAsset(e.target.value,S.style_pack);ANIM='base';build();go()}}},REG.archetypes.map(x=>el('option',{value:x.name,selected:!!a&&x.name===a.name},x.name))),
  el('div',{class:'mut',style:'margin:4px 0'},a?a.description:''));
 if(!a){
  L.append(el('div',{style:'color:var(--er)'},'This document names archetype "'+(((S.archetype||{}).name)||'?')+'", which is not in the registry. Pick one above to start a fresh asset.'));
 }else{
  // only packs that define every ramp the archetype can ask for (the same
  // rule tools/gen_assets.py uses), but never silently rewrite a loaded doc
  const styles=stylesFor(a);const opts=styles.slice();
  if(!opts.includes(S.style_pack))opts.unshift(S.style_pack);
  L.append(el('h3',{},'Style pack'),el('select',{on:{change:e=>{S.style_pack=e.target.value;S.palette_swap&&delete S.palette_swap;build();go()}}},opts.map(x=>el('option',{value:x,selected:x===S.style_pack},x))));
  if(Object.keys(a.size).length){L.append(el('h3',{},'Size'));S.archetype.size=S.archetype.size||{};L.append(...paramRows(a.size,S.archetype.size,()=>{if(!Object.keys(S.archetype.size).length)delete S.archetype.size;go()}))}
  if(Object.keys(a.params).length){L.append(el('h3',{},'Archetype parameters'));S.archetype.params=S.archetype.params||{};L.append(...paramRows(a.params,S.archetype.params,()=>{if(!Object.keys(S.archetype.params).length)delete S.archetype.params;go()}))}
  const ramps=REG.styles[S.style_pack]||[];
  if(ramps.length){L.append(el('h3',{},'Palette swap'));const ps=S.palette_swap=S.palette_swap||{};
   for(const r of ramps){if(r==='outline')continue;L.append(el('div',{class:'row'},el('label',{},r+' →'),el('select',{on:{change:e=>{if(e.target.value===r)delete ps[r];else ps[r]=e.target.value;if(!Object.keys(ps).length)delete S.palette_swap;go()}}},ramps.filter(x=>x!=='outline').map(o=>el('option',{value:o,selected:(ps[r]||r)===o},o)))))}
   if(!Object.keys(ps).length)delete S.palette_swap}
  const compat=REG.recipes.filter(r=>r.applies_to.includes(a.name));
  L.append(el('h3',{},'Building blocks ('+compat.length+')'));
  if(!compat.length)L.append(el('div',{class:'mut'},'No recipes for this archetype yet.'));
  const groups={};for(const r of compat)(groups[r.category]=groups[r.category]||[]).push(r);
  for(const[c,rs]of Object.entries(groups)){L.append(el('div',{class:'mut',style:'margin-top:8px'},c));
   for(const r of rs)L.append(el('div',{class:'rec'},el('div',{},r.name,el('small',{},r.description.slice(0,70))),el('button',{on:{click:()=>{S.features.push({recipe:r.name});build();go()}}},'+')))}
 }
 // right column: features + diagnostics + json
 const R=$('#right');R.replaceChildren(el('h3',{},'In this asset'));
 if(!S.features.length)R.append(el('div',{style:'color:var(--mu)'},'Nothing added yet. Use + on a building block.'));
 S.features.forEach((f,i)=>{const rec=REG.recipes.find(r=>r.name===f.recipe);f.params=f.params||{};
  const box=el('div',{class:'feat',on:{mouseenter:()=>{HOVA=reqOf(f);refreshOverlay()},mouseleave:()=>{HOVA=[];refreshOverlay()}}},
   el('div',{class:'hd'},f.recipe,el('span',{},
   el('button',{title:'up',on:{click:()=>{if(i){[S.features[i-1],S.features[i]]=[S.features[i],S.features[i-1]];build();go()}}}},'↑'),' ',
   el('button',{title:'remove',on:{click:()=>{S.features.splice(i,1);build();go()}}},'✕'))),
   ...paramRows(rec?rec.parameters:{},f.params,()=>{if(!Object.keys(f.params).length)delete f.params;go()}));
  if(!Object.keys(f.params).length)delete f.params;R.append(box)});
 R.append(el('div',{id:'diags'}),el('h3',{},'Asset JSON'),el('textarea',{id:'json',readOnly:true}),
  el('div',{class:'bar'},el('button',{on:{click:()=>navigator.clipboard.writeText(JSON.stringify(clean(),null,1))}},'Copy'),
   el('input',{type:'text',id:'sname',placeholder:'file name',value:'my_asset'}),
   el('button',{on:{click:save}},'Save to composer_out/'),el('button',{on:{click:dl}},'Download')));
 const bar=$('#bar');bar.replaceChildren(
  el('button',{on:{click:openDlg}},'Open…'),
  el('button',{on:{click:reloadLib}},'⟳ Reload library'),
  el('span',{},'Zoom '),el('select',{on:{change:e=>{ZOOM=+e.target.value;draw()}}},[2,3,4,6,8,10,12].map(z=>el('option',{value:z,selected:z===ZOOM},z+'×'))),
  el('label',{class:'mut',style:'margin-left:6px',title:'Anchor sockets from the atlas of the last render. Markers come from the base pose and do not move with animation offsets. Filled = a block in this asset needs the socket; hollow = free.'},' Anchors '),
  el('input',{type:'checkbox',checked:ANCH,on:{change:e=>{ANCH=e.target.checked;if(!ANCH)SELA=null;refreshOverlay()}}}),
  el('span',{},' Animation '),el('select',{id:'animsel',on:{change:e=>{ANIM=e.target.value;SEL=0;draw()}}}));
 refreshOverlay()}
function applyFix(ops){for(const op of ops){const p=op.path.split('/').slice(1).map(s=>s.replace(/~1/g,'/').replace(/~0/g,'~'));let o=S;for(let i=0;i<p.length-1;i++)o=o[p[i]];const k=p[p.length-1];
 if(op.op==='remove'){Array.isArray(o)?o.splice(+k,1):delete o[k]}else if(op.op==='replace'||op.op==='add'){if(Array.isArray(o)&&op.op==='add')o.splice(+k,0,op.value);else o[Array.isArray(o)?+k:k]=op.value}}build();go()}
async function go(){clearTimeout(debounce);debounce=setTimeout(doRender,120);const j=$('#json');if(j)j.value=JSON.stringify(clean(),null,1)}
async function doRender(){const my=++reqId;$('#status').textContent='rendering…';
 let res;try{res=await fetch('/api/render',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({asset:clean()})}).then(r=>r.json())}catch(e){$('#status').textContent='server error';ATLAS=null;SELA=null;refreshOverlay();return}
 if(my!==reqId)return;ATLAS=null;                                  // never keep a stale overlay
 if(res.error){$('#status').textContent=res.error;SELA=null;refreshOverlay();return}
 FR=res.frames;const rep=res.report||{};const D=$('#diags');D.replaceChildren();
 const ds=rep.diagnostics||[];$('#status').replaceChildren(el('span',{class:ds.length?'':'ok'},rep.status+(ds.length?' · '+ds.length+' diagnostic(s)':'')));
 const skip=['custom','extends','variants'].filter(k=>S[k]!==undefined);
 if(skip.length)$('#status').append(el('span',{style:'color:var(--mu)'},' · preview omits '+skip.join(', ')));
 for(const d of ds)D.append(el('div',{class:'diag'},el('code',{},d.code),' ',d.message,el('small',{},d.path),d.fix&&d.fix.length?el('button',{on:{click:()=>applyFix(d.fix)}},'Apply fix: '+d.fix.map(f=>f.op+' '+f.path).join(', ')):null,
  d.suggestions&&d.suggestions.length?el('small',{},'suggestions: '+d.suggestions.join(', ')):null));
 ATLAS=(rep.status==='PASS'&&Object.keys(FR).length)?(res.atlas||null):null;  // a failed render hides the overlay
 if(!ATLAS)SELA=null;
 const names=Object.keys(FR);const sel=$('#animsel');sel.replaceChildren(...names.map(n=>el('option',{value:n,selected:n===ANIM},n)));if(!names.includes(ANIM))ANIM=names[0]||'base';sel.value=ANIM;draw();refreshOverlay()}
// ---- anchors overlay --------------------------------------------------
// Everything here is derived from the asset state (which features are
// attached) plus ATLAS, the atlas of the LAST successful render response.
// There is no second copy of any asset data, and no hard-coded table:
// positions come from ATLAS.anchors, which the compiler resolves for the
// asset's own size/params.
const recOf=n=>REG.recipes.find(r=>r.name===n)||null;
const reqOf=f=>(recOf(f.recipe)||{}).requires_anchors||[];
const usesAnchor=n=>S.features.some(f=>reqOf(f).includes(n));
const anchorList=()=>{const a=ATLAS&&ATLAS.anchors;if(!a||typeof a!=='object')return[];
 return Object.entries(a).filter(([n,v])=>v&&Array.isArray(v.at)&&v.at.length===2)};
function refreshOverlay(){paintAnchors();paintChips();paintPanel();paintFeatures()}
function selectAnchor(n){SELA=SELA===n?null:n;refreshOverlay()}
function paintAnchors(){const ov=$('#ovl');if(!ov)return;ov.replaceChildren();
 if(!ANCH)return;
 const L=anchorList();
 // Sockets that share coordinates (head/head_center, mirrored pairs that
 // collapse) are nudged apart on a circle so each keeps its own click
 // target; a lone marker sits exactly at ((x+0.5)*zoom, (y+0.5)*zoom).
 const at={};for(const [n,v] of L){const k=v.at[0]+','+v.at[1];(at[k]=at[k]||[]).push(n)}
 for(const [n,v] of L){const g=at[v.at[0]+','+v.at[1]],i=g.indexOf(n),k=g.length>1;
  const dx=k?Math.cos(2*Math.PI*i/g.length)*5:0,dy=k?Math.sin(2*Math.PI*i/g.length)*5:0;
  ov.append(el('button',{class:'anc'+(usesAnchor(n)?' on':'')+(SELA===n?' sel':'')+(HOVA.includes(n)?' hi':''),
   title:n+' @ ['+v.at[0]+', '+v.at[1]+']',
   style:'left:'+((v.at[0]+0.5)*ZOOM+dx)+'px;top:'+((v.at[1]+0.5)*ZOOM+dy)+'px',
   on:{click:()=>selectAnchor(n)}}))}}
function paintChips(){const c=$('#chips');if(!c)return;c.replaceChildren();
 if(!ANCH)return;
 const L=anchorList();if(!L.length)return;
 c.append(el('span',{class:'mut'},'sockets:'));
 for(const [n,v] of L)c.append(el('button',{class:'chip'+(usesAnchor(n)?' on':'')+(SELA===n?' sel':'')+(HOVA.includes(n)?' hi':''),
  title:n+' @ ['+v.at[0]+', '+v.at[1]+']',on:{click:()=>selectAnchor(n)}},n))}
function paintPanel(){const p=$('#apanel');if(!p)return;p.replaceChildren();
 if(!SELA||!ANCH)return;
 const hit=anchorList().find(([n])=>n===SELA);if(!hit)return;
 const [n,v]=hit;
 const users=S.features.filter(f=>reqOf(f).includes(n));
 const a=arch(),name=(a&&a.name)||S.archetype.name;
 const compat=REG.recipes.filter(r=>(r.applies_to||[]).includes(name)&&(r.requires_anchors||[]).includes(n));
 p.append(el('h3',{},'Socket '+n),
  el('div',{class:'kv'},el('span',{},'part'),el('span',{},v.part||'?')),
  el('div',{class:'kv'},el('span',{},'position'),el('span',{},'['+v.at[0]+', '+v.at[1]+']')),
  el('div',{class:'kv'},el('span',{},'used by'),el('span',{},users.length?users.map(f=>f.recipe).join(', '):'nothing in this asset yet')),
  el('h3',{},'Blocks for this socket ('+compat.length+')'));
 if(!compat.length)p.append(el('div',{class:'mut'},'no block uses this socket yet'));
 for(const r of compat)p.append(el('div',{class:'rec'},
  el('div',{},r.name,el('small',{},(r.description||'').slice(0,70))),
  el('button',{title:'add '+r.name,on:{click:()=>{S.features.push({recipe:r.name});build();go()}}},'+')));
 p.append(el('div',{class:'bar'},el('button',{on:{click:()=>{SELA=null;refreshOverlay()}}},'close socket panel')))}
function paintFeatures(){const boxes=document.querySelectorAll('#right .feat');
 boxes.forEach((b,i)=>{const f=S.features[i];b.classList.toggle('hi',!!f&&!!SELA&&reqOf(f).includes(SELA))})}
function draw(){clearInterval(timer);const v=$('#view'),s=$('#strip');v.replaceChildren();s.replaceChildren();const fr=FR[ANIM]||[];if(!fr.length){v.append(el('div',{style:'color:var(--mu)'},'No frames (fix the diagnostics).'));return}
 const main=el('img',{src:'data:image/png;base64,'+fr[0]});
 const frame=el('span',{class:'frame',id:'frame'},main,el('div',{id:'ovl'}));
 main.onload=()=>{main.style.width=main.naturalWidth*ZOOM+'px';const o=$('#ovl');if(o&&!o.children.length)paintAnchors()};
 v.append(frame);
 fr.forEach((b,i)=>{const t=el('img',{src:'data:image/png;base64,'+b,class:i===0?'on':'',on:{click:()=>{clearInterval(timer);main.src='data:image/png;base64,'+b;[...s.children].forEach(c=>c.classList.remove('on'));t.classList.add('on')}}});t.onload=()=>{t.style.width=t.naturalWidth*2+'px'};s.append(t)});
 if(fr.length>1){let i=0;const tpl=(S.animations[ANIM]||{}).template;const A=arch()||{animations:{}};const fps=(A.animations[tpl]||{}).fps||8;timer=setInterval(()=>{i=(i+1)%fr.length;main.src='data:image/png;base64,'+fr[i];[...s.children].forEach((c,j)=>c.classList.toggle('on',j===i))},1000/fps)}}
async function reloadLib(){try{REG=await fetch('/api/registry?refresh=1').then(r=>r.json())}catch(e){alert('reload failed');return}build();go()}
async function post(path,payload){return fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}).then(r=>r.json())}
function closeOvl(){document.querySelectorAll('.ovl').forEach(x=>x.remove())}
async function openDlg(){closeOvl();
 const box=el('div',{class:'ovl'});const b=el('div',{class:'ovlbox'});
 b.append(el('h3',{},'Open an asset JSON'),el('div',{id:'brow'}),
  el('div',{class:'bar'},el('button',{on:{click:closeOvl}},'Cancel')));
 box.append(b);box.addEventListener('click',e=>{if(e.target===box)closeOvl()});
 document.body.append(box);await browseTo(null)}
async function browseTo(dir){const b=$('#brow');if(!b)return;
 b.replaceChildren(el('div',{class:'mut'},'loading…'));
 let r;try{r=await post('/api/browse',{dir})}catch(e){b.replaceChildren(el('div',{style:'color:var(--er)'},'server error'));return}
 if(r.error){b.replaceChildren(el('div',{style:'color:var(--er)'},r.error));return}
 b.replaceChildren();
 if(r.parent)b.append(el('button',{class:'blk',on:{click:()=>browseTo(r.parent)}},'▲ up'));
 b.append(el('div',{class:'mut',style:'margin:6px 0;word-break:break-all'},r.dir));
 for(const d of r.dirs)b.append(el('button',{class:'blk',on:{click:()=>browseTo(r.dir+'/'+d)}},d+'/'));
 for(const f of r.files)b.append(el('button',{class:'blk',on:{click:()=>loadInto(r.dir+'/'+f)}},f))}
async function loadInto(path){let r;try{r=await post('/api/load',{path})}catch(e){alert('server error');return}
 if(r.error){alert(r.error);return}
 const d=JSON.parse(JSON.stringify(r.asset));
 d.arcforge=d.arcforge||'2.0';
 d.asset=d.asset&&typeof d.asset==='object'?d.asset:{id:'composer.preview',type:'character',version:'1.0.0'};
 d.target=d.target&&typeof d.target==='object'?d.target:{profile:'arcade1-draft'};
 d.style_pack=typeof d.style_pack==='string'?d.style_pack:Object.keys(REG.styles)[0];
 d.archetype=d.archetype&&d.archetype.name?d.archetype:{name:REG.archetypes[0].name};
 d.features=Array.isArray(d.features)?d.features:[];
 d.animations=d.animations&&typeof d.animations==='object'?d.animations:{};
 S=d;ANIM='base';SEL=0;
 const sf=$('#sname');if(sf)sf.value=(path.split('/').pop()||'asset').replace(/\.json$/,'');
 closeOvl();build();go()}
async function save(){const r=await fetch('/api/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({asset:clean(),name:$('#sname').value})}).then(r=>r.json());alert(r.saved?'Saved '+r.saved:r.error)}
function dl(){const a=el('a',{href:URL.createObjectURL(new Blob([JSON.stringify(clean(),null,1)],{type:'application/json'})),download:($('#sname').value||'asset')+'.json'});a.click()}
(async()=>{REG=await fetch('/api/registry').then(r=>r.json());if(REG.error){document.body.textContent=REG.error;return}
 const first=REG.archetypes.find(a=>REG.recipes.some(r=>r.applies_to.includes(a.name)))||REG.archetypes[0];S=newAsset(first.name);build();go()})();
</script></body></html>"""


def main():
    global ROOT, BIN, PORT, ROOTS
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None, help="arcforge directory (contains build/arcforge)")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    here = os.path.dirname(os.path.abspath(__file__))
    cands = [a.root] if a.root else None
    cands = cands or [os.path.join(here, ".."), os.path.join(here, "..", "arcforge"),
                      os.getcwd(), os.path.join(os.getcwd(), "arcforge")]
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "build", "arcforge")):
            ROOT = os.path.abspath(c)
            break
    if not ROOT:
        sys.exit("cannot find build/arcforge; run `make -C c` in the arcforge dir, or pass --root")
    BIN = os.path.join(ROOT, "build", "arcforge")
    PORT = a.port
    # Open may read the arcforge root (library_src/, examples/, ...) and
    # nothing else but this tool's own output directory.
    ROOTS = [os.path.realpath(ROOT),
             os.path.realpath(os.path.join(os.getcwd(), "composer_out"))]
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    print("ArcForge Composer on http://127.0.0.1:%d  (root %s)" % (a.port, ROOT))
    print("Open reads: %s" % ", ".join(ROOTS))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
