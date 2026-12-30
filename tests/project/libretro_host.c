/* Minimal frontend: load core + content, fill SAVE_RAM from the .srm AFTER
 * load (as RetroArch does), run 3 frames, write SAVE_RAM back. */
#include <assert.h>
#include <dlfcn.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include "libretro.h"

static bool env(unsigned c, void *d) { (void)c; (void)d; return true; }
static void video(const void *d, unsigned w, unsigned h, size_t p)
{ (void)d; (void)w; (void)h; (void)p; }
static size_t audio(const int16_t *d, size_t n) { (void)d; return n; }
static void poll_cb(void) {}
static int16_t state(unsigned a, unsigned b, unsigned c, unsigned d)
{ (void)a; (void)b; (void)c; (void)d; return 0; }

#define SYM(n) __typeof__(n) *p_##n; *(void **)&p_##n = dlsym(h, #n); assert(p_##n)

int main(int argc, char **argv)
{
    static uint8_t rom[1 << 22];
    assert(argc == 4);
    void *h = dlopen(argv[1], RTLD_NOW);
    assert(h);
    SYM(retro_set_environment); SYM(retro_set_video_refresh);
    SYM(retro_set_audio_sample_batch); SYM(retro_set_input_poll);
    SYM(retro_set_input_state); SYM(retro_init); SYM(retro_load_game);
    SYM(retro_get_memory_data); SYM(retro_get_memory_size); SYM(retro_run);

    FILE *f = fopen(argv[2], "rb");
    assert(f);
    const size_t n = fread(rom, 1, sizeof rom, f);
    fclose(f);
    p_retro_set_environment(env);
    p_retro_set_video_refresh(video);
    p_retro_set_audio_sample_batch(audio);
    p_retro_set_input_poll(poll_cb);
    p_retro_set_input_state(state);
    p_retro_init();
    const struct retro_game_info g = { argv[2], rom, n, NULL };
    assert(p_retro_load_game(&g));

    void *ram = p_retro_get_memory_data(RETRO_MEMORY_SAVE_RAM);
    const size_t size = p_retro_get_memory_size(RETRO_MEMORY_SAVE_RAM);
    assert(ram && size == 131072);
    if ((f = fopen(argv[3], "rb"))) {
        assert(fread(ram, 1, size, f) == size);
        fclose(f);
    }
    for (int i = 0; i < 3; i++)
        p_retro_run();
    f = fopen(argv[3], "wb");
    assert(f && fwrite(ram, 1, size, f) == size);
    fclose(f);
    return 0;
}
