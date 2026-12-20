// nuld-av's example: plays what tools/avsrv.py serves on the PC named in config.ini. The modules a program must load
// and the network set-up are here; the playing is three calls (nav_net_open, nav_play, nav_net_close).
//
// On a USB stick: this ELF anywhere, and a folder ipubench/ with config.ini:
//   [red]   ip = dhcp            (or ip / mascara / puerta for a fixed address)
//   [link]  servidor = 192.168.1.10
// What the player says is written to ipubench/results.txt.
#include <debug.h>

#include <dma.h>
#include <draw.h>
#include <draw2d.h>
#include <draw_buffers.h>
#include <draw_tests.h>
#include <graph.h>
#include <graph_vram.h>

#define NEWLIB_PORT_AWARE
#include <fileXio_rpc.h>
#include <iopcontrol.h>
#include <kernel.h>
#include <loadfile.h>
#include <netman.h>
#include <ps2ips.h>
#include <sbv_patches.h>
#include <sifrpc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>

#include "ini.h"
#include "nuldav.h"

int remoteplay_init(u32 server_ip);
int remoteplay_start(void);
void remoteplay_stop(void);

static const char *dir = "mass0:/ipubench/"; // or host:ipubench/ next to the ELF (PCSX2 without a stick)
static char path[64];
static const char *in_dir(const char *name) { snprintf(path, sizeof path, "%s%s", dir, name); return path; }
#define IRX(m) extern unsigned char m##_irx[]; extern unsigned int size_##m##_irx
IRX(iomanX); IRX(fileXio); IRX(bdm); IRX(bdmfs_fatfs); IRX(usbd_mini); IRX(usbmass_bd_mini);
IRX(libsd); IRX(audsrv); IRX(ps2dev9); IRX(netman); IRX(smap); IRX(ps2ip_nm); IRX(ps2ips); IRX(netring); IRX(sio2man); IRX(padman);

static int load(unsigned char *irx, unsigned int size)
{
	int r = 0;
	return SifExecModuleBuffer(irx, size, 0, NULL, &r) >= 0 && r != 1;
}

void logline(const char *line)
{
	// closed after every line: on a FAT stick the file's size is only written on close
	FILE *f = fopen(in_dir("results.txt"), "a");
	if (f) fputs(line, f), fclose(f);
}

static u32 aton(const char *s)
{
	unsigned a = 0, b = 0, c = 0, d = 0;
	sscanf(s, "%u.%u.%u.%u", &a, &b, &c, &d);
	return a | b << 8 | c << 16 | d << 24;
}

static int wait_for(int (*ok)(void))
{
	for (int t = 0; t < 10 && !ok(); t++) sleep(1);
	return ok();
}
static int link_up(void) { return NetManIoctl(NETMAN_NETIF_IOCTL_GET_LINK_STATUS, NULL, 0, NULL, 0) == NETMAN_NETIF_ETH_LINK_STATE_UP; }
static int dhcp_bound(void)
{
	t_ip_info ip;
	return ps2ip_getconfig("sm0", &ip) >= 0 && ip.dhcp_status == DHCP_STATE_BOUND;
}



/* PS2P: fuente bitmap 3x5 integrada. */
static qword_t ps2p_packet[2048] __attribute__((aligned(16)));

static const unsigned char ps2p_font[36][5] = {
    {2,5,7,5,5}, {6,5,6,5,6}, {3,4,4,4,3}, {6,5,5,5,6},
    {7,4,6,4,7}, {7,4,6,4,4}, {3,4,5,5,3}, {5,5,7,5,5},
    {7,2,2,2,7}, {1,1,1,5,2}, {5,5,6,5,5}, {4,4,4,4,7},
    {5,7,7,5,5}, {5,7,7,7,5}, {2,5,5,5,2}, {6,5,6,4,4},
    {2,5,5,3,1}, {6,5,6,5,5}, {3,4,2,1,6}, {7,2,2,2,2},
    {5,5,5,5,7}, {5,5,5,5,2}, {5,5,7,7,5}, {5,5,2,5,5},
    {5,5,2,2,2}, {7,1,2,4,7},
    {2,5,5,5,2}, {2,6,2,2,7}, {6,1,2,4,7},
    {6,1,2,1,6}, {5,5,7,1,1}, {7,4,6,1,6},
    {3,4,6,5,2}, {7,1,2,2,2}, {2,5,2,5,2},
    {2,5,3,1,6}
};

static int ps2p_index(char c)
{
    if (c >= 'A' && c <= 'Z') return c - 'A';
    if (c >= '0' && c <= '9') return 26 + c - '0';
    return -1;
}

static qword_t *ps2p_rect(qword_t *q, float x1, float y1,
                          float x2, float y2,
                          int r, int g, int b)
{
    rect_t v;
    v.v0.x = x1; v.v0.y = y1; v.v0.z = 1;
    v.v1.x = x2; v.v1.y = y2; v.v1.z = 1;
    v.color.r = r; v.color.g = g; v.color.b = b;
    v.color.a = 0x80; v.color.q = 1.0f;
    return draw_rect_filled(q, 0, &v);
}

static qword_t *ps2p_line(qword_t *q, float x1, float y1,
                          float x2, float y2,
                          int r, int g, int b)
{
    line_t v;
    v.v0.x = x1; v.v0.y = y1; v.v0.z = 1;
    v.v1.x = x2; v.v1.y = y2; v.v1.z = 1;
    v.color.r = r; v.color.g = g; v.color.b = b;
    v.color.a = 0x80; v.color.q = 1.0f;
    return draw_line(q, 0, &v);
}

/* Agrupa píxeles contiguos para reducir el tamaño del paquete GIF. */
static qword_t *ps2p_text(qword_t *q, int x, int y,
                          int scale, const char *str,
                          int r, int g, int b)
{
    while (*str) {
        int index = ps2p_index(*str++);
        if (index < 0) {
            x += 4 * scale;
            continue;
        }

        for (int row = 0; row < 5; row++) {
            unsigned char bits = ps2p_font[index][row];
            for (int col = 0; col < 3;) {
                if (!(bits & (1 << (2 - col))) ) {
                    col++;
                    continue;
                }
                int first = col;
                while (col < 3 && (bits & (1 << (2 - col))))
                    col++;
                q = ps2p_rect(q,
                    x + first * scale, y + row * scale,
                    x + col * scale, y + (row + 1) * scale,
                    r, g, b);
            }
        }
        x += 4 * scale;
    }
    return q;
}

static void ps2p_splash(void)
{
    const int W = 640, H = 448;

    /* GS_PSMCT32 = 0. No se utiliza z-buffer. */
    int fb = graph_vram_allocate(W, H, 0, GRAPH_ALIGN_PAGE);
    if (fb < 0) return;

    framebuffer_t frame = {
        (unsigned int)fb, W, 0, 0
    };
    zbuffer_t z = {0, 0, 0, 0, 0};

    graph_initialize(fb, W, H, 0, 0, 0);
    graph_enable_output();

    qword_t *q = ps2p_packet;
    q = draw_setup_environment(q, 0, &frame, &z);
    q = draw_primitive_xyoffset(q, 0, 2048.0f, 2048.0f);
    q = draw_disable_tests(q, 0, &z);

    /* Fondo azul marino y panel. */
    q = draw_clear(q, 0, 0, 0, W, H, 5, 12, 34);
    q = ps2p_rect(q, 35, 52, 605, 396, 12, 30, 68);
    q = ps2p_rect(q, 41, 58, 599, 390, 5, 15, 42);

    /* Logotipo PS2P. */
    int c1 = 65, c2 = 170, c3 = 255;

    /* P */
    q = ps2p_line(q, 105, 135, 105, 245, c1,c2,c3);
    q = ps2p_line(q, 105, 135, 165, 135, c1,c2,c3);
    q = ps2p_line(q, 165, 135, 165, 190, c1,c2,c3);
    q = ps2p_line(q, 165, 190, 105, 190, c1,c2,c3);

    /* S */
    q = ps2p_line(q, 205, 135, 265, 135, c1,c2,c3);
    q = ps2p_line(q, 205, 135, 205, 190, c1,c2,c3);
    q = ps2p_line(q, 205, 190, 265, 190, c1,c2,c3);
    q = ps2p_line(q, 265, 190, 265, 245, c1,c2,c3);
    q = ps2p_line(q, 205, 245, 265, 245, c1,c2,c3);

    /* 2 */
    q = ps2p_line(q, 305, 135, 365, 135, c1,c2,c3);
    q = ps2p_line(q, 365, 135, 365, 190, c1,c2,c3);
    q = ps2p_line(q, 365, 190, 305, 245, c1,c2,c3);
    q = ps2p_line(q, 305, 245, 365, 245, c1,c2,c3);

    /* P */
    q = ps2p_line(q, 405, 135, 465, 135, c1,c2,c3);
    q = ps2p_line(q, 405, 135, 405, 245, c1,c2,c3);
    q = ps2p_line(q, 465, 135, 465, 190, c1,c2,c3);
    q = ps2p_line(q, 465, 190, 405, 190, c1,c2,c3);

    q = ps2p_line(q, 105, 270, 535, 270, 35, 105, 190);

    /* Subtítulo completo, centrado. */
    q = ps2p_text(q, 172, 292, 3,
                  "PLAYSTATION 2 REMOTE PLAY",
                  225, 235, 255);

    /* Símbolo triángulo. */
    q = ps2p_line(q, 170, 355, 185, 330, c1,c2,c3);
    q = ps2p_line(q, 185, 330, 200, 355, c1,c2,c3);
    q = ps2p_line(q, 200, 355, 170, 355, c1,c2,c3);

    /* Círculo octogonal. */
    q = ps2p_line(q, 270, 330, 285, 330, c1,c2,c3);
    q = ps2p_line(q, 285, 330, 300, 345, c1,c2,c3);
    q = ps2p_line(q, 300, 345, 300, 355, c1,c2,c3);
    q = ps2p_line(q, 300, 355, 285, 370, c1,c2,c3);
    q = ps2p_line(q, 285, 370, 270, 370, c1,c2,c3);
    q = ps2p_line(q, 270, 370, 255, 355, c1,c2,c3);
    q = ps2p_line(q, 255, 355, 255, 345, c1,c2,c3);
    q = ps2p_line(q, 255, 345, 270, 330, c1,c2,c3);

    /* Cruz. */
    q = ps2p_line(q, 365, 330, 395, 370, c1,c2,c3);
    q = ps2p_line(q, 395, 330, 365, 370, c1,c2,c3);

    /* Cuadrado. */
    q = ps2p_line(q, 455, 330, 485, 330, c1,c2,c3);
    q = ps2p_line(q, 485, 330, 485, 370, c1,c2,c3);
    q = ps2p_line(q, 485, 370, 455, 370, c1,c2,c3);
    q = ps2p_line(q, 455, 370, 455, 330, c1,c2,c3);

    q = draw_finish(q);
    dma_channel_send_normal(DMA_CHANNEL_GIF, (void *)ps2p_packet,
                            q - ps2p_packet, 0, 0);
    dma_wait_fast();
    draw_wait_finish();
}



int main(void)
{
	static ini cfg;
	char line[160];
	while (!SifIopReset("", 0)) {}
	while (!SifIopSync()) {}
	SifInitRpc(0);
	sbv_patch_enable_lmb();
	sbv_patch_disable_prefix_check();
	init_scr();
     ps2p_splash();
     // the stick (for config.ini and the log), sound, then the network: the Ethernet driver in its modular build
	// (smap-modular-netman.irx), which netring.irx hooks for the fast path
	int ok = load(iomanX_irx, size_iomanX_irx) && load(fileXio_irx, size_fileXio_irx);
	if (ok) fileXioInit();
    ok = ok && load(sio2man_irx, size_sio2man_irx) && load(padman_irx, size_padman_irx);
	ok = ok && load(bdm_irx, size_bdm_irx) && load(bdmfs_fatfs_irx, size_bdmfs_fatfs_irx) && load(usbd_mini_irx, size_usbd_mini_irx) &&
	     load(usbmass_bd_mini_irx, size_usbmass_bd_mini_irx)  && load(libsd_irx, size_libsd_irx) && load(audsrv_irx, size_audsrv_irx) &&
	     load(ps2dev9_irx, size_ps2dev9_irx) && load(netman_irx, size_netman_irx) && load(smap_irx, size_smap_irx) &&
	     load(ps2ip_nm_irx, size_ps2ip_nm_irx) && load(ps2ips_irx, size_ps2ips_irx) && load(netring_irx, size_netring_irx);
	if (!ok) { scr_printf("a module did not load\n"); SleepThread(); }
	for (int i = 0; i < 10 && !ini_load(&cfg, in_dir("config.ini")); i++) { // the stick mounts a while after
		if (i == 3) dir = "host:ipubench/";
		else sleep(1);
	}
	const char *srv = ini_get(&cfg, "link", "servidor", ""), *ip = ini_get(&cfg, "red", "ip", "dhcp");
	if (!*srv) { scr_printf("no ipubench/config.ini with [link] servidor\n"); SleepThread(); }
	remove(in_dir("results.txt"));

	NetManInit();
	int dhcp = !strcasecmp(ip, "dhcp");
	t_ip_info info;
	if (ps2ip_init() < 0 || ps2ip_getconfig("sm0", &info) < 0) { scr_printf("no network stack\n"); SleepThread(); }
	info.dhcp_enabled = dhcp;
	if (!dhcp) {
		u32 a = aton(ip), k = aton(ini_get(&cfg, "red", "mascara", "255.255.255.0")), g = aton(ini_get(&cfg, "red", "puerta", ""));
		memcpy(&info.ipaddr, &a, 4), memcpy(&info.netmask, &k, 4), memcpy(&info.gw, &g, 4);
	}
	ps2ip_setconfig(&info);
	if (!wait_for(link_up) || (dhcp && !wait_for(dhcp_bound))) { scr_printf("no link or no address\n"); SleepThread(); }

    int rp_result = remoteplay_init(aton(srv));
    if (rp_result < 0) {
        snprintf(line, sizeof line, "DualShock 2 initialization failed: %d\\n", rp_result);
        logline(line);
    }
 else if (remoteplay_start() < 0) {
        logline("RemotePlay: error al iniciar hilo del mando\n");
    }

	nav_source src;
	nav_stats st = {0};
	int r = nav_net_open(aton(srv), 8091, 2600, &src);
	if (r < 0) snprintf(line, sizeof line, "no stream from %s:8091 (tools/avsrv.py): %d\n", srv, r);
	else {
		// [link] vivo = 1: the PC's screen from tools/livesrv.py, shown as it comes; else a video from tools/avsrv.py
		r = (atoi(ini_get(&cfg, "link", "vivo", "0")) ? nav_play_live : nav_play)(&src, logline, &st);
		snprintf(line, sizeof line, "nav_play %d: %d of %d pictures shown, %d dropped, %d late; %u datagrams sent again\n", r,
		         st.shown, st.pictures, st.dropped, st.late, nav_net_gaps());
		nav_net_close();
	}
	remoteplay_stop();
	logline(line);
	init_scr(); // the player left 720p and a black screen
	scr_printf("%s", line);
	SleepThread();
	return 0;
}
