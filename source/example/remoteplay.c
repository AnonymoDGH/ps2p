#include <errno.h>
#include <tamtypes.h>
#include <libpad.h>
#include <kernel.h>
#include <delaythread.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <string.h>
#include <unistd.h>
#include <stdio.h>
void logline(const char *line);

static unsigned char padBuf[256] __attribute__((aligned(64)));
static int remote_fd = -1;
static struct sockaddr_in remote_addr;
static int pad_ready = 0;

static int wait_pad_ready(int port, int slot, int stable_only)
{
    int state;
    int i;

    for (i = 0; i < 300; i++) {
        state = padGetState(port, slot);

        if (state == PAD_STATE_STABLE)
            return 0;

        if (!stable_only && state == PAD_STATE_FINDCTP1)
            return 0;

        usleep(10000);
    }

    return -1;
}

int remoteplay_init(u32 server_ip)
{
    int modes;
    int i;
    int found = 0;

    memset(&remote_addr, 0, sizeof(remote_addr));
    remote_addr.sin_len = sizeof(remote_addr);
    remote_addr.sin_family = AF_INET;
    remote_addr.sin_port = htons(8092);
    remote_addr.sin_addr.s_addr = server_ip;

    remote_fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (remote_fd < 0)
        return -1;

    padInit(0);

    if (padPortOpen(0, 0, padBuf) == 0)
        return -2;

    if (wait_pad_ready(0, 0, 0) < 0)
        return -3;

    modes = padInfoMode(0, 0, PAD_MODETABLE, -1);

    for (i = 0; i < modes; i++) {
        if (padInfoMode(0, 0, PAD_MODETABLE, i) == PAD_TYPE_DUALSHOCK) {
            found = 1;
            break;
        }
    }

    if (!found)
        return -4;

    padSetMainMode(0, 0, PAD_MMODE_DUALSHOCK, PAD_MMODE_LOCK);

    if (wait_pad_ready(0, 0, 1) < 0)
        return -5;

    pad_ready = 1;
    return 0;
}

void remoteplay_poll(void)
{
    static int last_state = -1;
    static int last_req = -1;
    static int logged_read = 0;
    static int logged_send = 0;
static int logged_send_error = 0;

    struct padButtonStatus p;
    unsigned char packet[12] = {
        'R', 'P', 'D', '1', 0, 0, 128, 128, 128, 128, 0, 0
    };
    int state;
    int req_state;
    int sent;
    unsigned short buttons;
    char line[96];

    if (remote_fd < 0 || !pad_ready)
        return;

    state = padGetState(0, 0);
    req_state = padGetReqState(0, 0);

    if (state != last_state || req_state != last_req) {
        sprintf(line, "RemotePlay: pad state=%d req=%d\n",
                state, req_state);
        logline(line);
        last_state = state;
        last_req = req_state;
    }

    if (state != PAD_STATE_STABLE)
        return;

    if (padRead(0, 0, &p) == 0) {
        if (!logged_read) {
            logline("RemotePlay: padRead no entrega datos\n");
            logged_read = 1;
        }
        return;
    }

    buttons = (unsigned short)(~p.btns);
    packet[4] = buttons & 0xff;
    packet[5] = (buttons >> 8) & 0xff;
    packet[6] = p.ljoy_h;
    packet[7] = p.ljoy_v;
    packet[8] = p.rjoy_h;
    packet[9] = p.rjoy_v;

    sent = sendto(remote_fd, packet, sizeof(packet), 0,
                  (struct sockaddr *)&remote_addr, sizeof(remote_addr));

    if (!logged_send) {
        if (sent == sizeof(packet))
            logline("RemotePlay: paquete UDP enviado\n");
        else
            logline("RemotePlay: ERROR enviando paquete UDP\n");
        logged_send = 1;
    }
    if (sent != sizeof(packet) && !logged_send_error) {
        sprintf(line, "RemotePlay: sendto=%d errno=%d\n", sent, errno);
        logline(line);
        logged_send_error = 1;
    }
}


/* Hilo independiente para leer el DualShock 2 */
extern void *_gp;

static ee_thread_t rp_thread;
static unsigned char rp_stack[0x4000] __attribute__((aligned(16)));
static volatile int rp_running = 0;
static volatile int rp_exited = 1;
static int rp_thread_id = -1;

static void rp_thread_main(void *arg)
{
    (void)arg;

    while (rp_running) {
        remoteplay_poll();
        DelayThread(16000);
    }

    rp_exited = 1;
    ExitDeleteThread();
}

int remoteplay_start(void)
{
    if (remote_fd < 0 || !pad_ready)
        return -1;

    if (rp_thread_id >= 0)
        return 0;

    memset(&rp_thread, 0, sizeof(rp_thread));
    rp_thread.func = rp_thread_main;
    rp_thread.stack = rp_stack;
    rp_thread.stack_size = sizeof(rp_stack);
    rp_thread.gp_reg = &_gp;
    rp_thread.initial_priority = 0x40;
    rp_thread.attr = 0;
    rp_thread.option = 0;

    rp_running = 1;
    rp_exited = 0;

    rp_thread_id = CreateThread(&rp_thread);
    if (rp_thread_id < 0) {
        rp_thread_id = -1;
        rp_running = 0;
        rp_exited = 1;
        return -2;
    }

    if (StartThread(rp_thread_id, NULL) < 0) {
        DeleteThread(rp_thread_id);
        rp_thread_id = -1;
        rp_running = 0;
        rp_exited = 1;
        return -3;
    }

    logline("RemotePlay: hilo independiente iniciado\n");
    return 0;
}

void remoteplay_stop(void)
{
    if (rp_thread_id >= 0) {
        rp_running = 0;

        while (!rp_exited)
            DelayThread(1000);

        rp_thread_id = -1;
        logline("RemotePlay: hilo del mando detenido\n");
    }

    if (remote_fd >= 0) {
        close(remote_fd);
        remote_fd = -1;
    }

    pad_ready = 0;
}
