/* Project Store smoke ROM, following the editor's flow. Each boot: find
 * "main" (a 30x14 level) and bump tile 0, or create it if NOT_FOUND. Any
 * other error leaves the store alone. Green = OK, red = error. */
#include "arcade1.h"
#include "project.h"

#define TYPE_LEVEL 2            /* this game's own numbering */

int      boots, status;         /* read by `arcade1 run --vars` */
uint32_t level_id;
static uint8_t tiles[14][30];

int main(void)
{
    arcade1_project_info_t info;

    status = (int)arcade1_project_find("main", &level_id);
    if (status == A1P_OK) {
        status = (int)arcade1_project_read(level_id, tiles, sizeof tiles,
                                           &info);
        if (status == A1P_OK && (info.type != TYPE_LEVEL ||
            info.version != 1 || info.size != sizeof tiles ||
            tiles[13][29] != 30))
            status = -1;
        if (status == A1P_OK) {
            tiles[0][0]++;
            status = (int)arcade1_project_update(level_id, TYPE_LEVEL, 1,
                                                 tiles, sizeof tiles);
        }
    } else if (status == A1P_NOT_FOUND) {
        for (int i = 0; i < 30; i++)
            tiles[13][i] = (uint8_t)(i + 1);
        tiles[0][0] = 1;
        status = (int)arcade1_project_create("main", TYPE_LEVEL, 1, tiles,
                                             sizeof tiles, &level_id);
    }
    if (status == A1P_OK)
        boots = tiles[0][0];
    for (;;) {
        arcade1_clear(status == A1P_OK ? 0x07E0 : 0xF800);
        arcade1_present();
    }
}
