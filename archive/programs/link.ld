/* ARCADE-1 guest linker script (milestone 10).
 *
 * Memory map (v0.3; matches src/arcade1/memory.h and programs/arcade1_map.h):
 *   ROM 0x00000000..0x003FFFFF    4 MiB  code + read-only data + the stored
 *                                        image of .data
 *   RAM 0x20000000..0x2007FFFF  512 KiB  .data/.bss + stack (grows down from
 *                                        the top, 0x20080000)
 *
 * .text.init (crt0's _start) is forced to ROM base so it sits at 0x0000 —
 * where the CPU resets. .data is *stored* in ROM (LMA) but *lives* in RAM
 * (VMA); crt0 copies it at startup. That keeps the flat objcopy image
 * contiguous ([code][.data image], no ROM->RAM gap) so it fits the ROM.
 */

MEMORY
{
    rom (rx)  : ORIGIN = 0x00000000, LENGTH = 4M
    ram (rwx) : ORIGIN = 0x20000000, LENGTH = 512K
}

ENTRY(_start)

SECTIONS
{
    .text :
    {
        KEEP(*(.text.init))              /* _start must be at 0x0000 */
        *(.text .text.*)
        *(.rodata .rodata.*)
        *(.srodata .srodata.*)
        . = ALIGN(4);                    /* the runtime follows, 4-aligned: */
        *(.arcade1.text)                 /* crt0's memcpy/memset/memmove, */
                                         /* appended last: the guest's own */
                                         /* code and rodata keep their      */
                                         /* addresses when the runtime      */
                                         /* grows (goldens stay stable)     */
    } > rom

    .data :
    {
        . = ALIGN(4);
        _sdata = .;                      /* VMA: RAM  */
        *(.data .data.*)
        *(.sdata .sdata.*)
        . = ALIGN(4);
        _edata = .;
    } > ram AT > rom                     /* stored in ROM, lives in RAM */

    .bss (NOLOAD) :
    {
        . = ALIGN(4);
        _sbss = .;
        *(.bss .bss.*)
        *(.sbss .sbss.*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
    } > ram

    _sidata   = LOADADDR(.data);         /* LMA: ROM */
    _stack_top = ORIGIN(ram) + LENGTH(ram);

    /DISCARD/ :
    {
        *(.comment)
        *(.note)
        *(.riscv.attributes)
    }
}
