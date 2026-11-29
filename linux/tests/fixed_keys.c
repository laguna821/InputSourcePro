/* GPL-3.0. Test-only virtual keyboard with the host's US/Hangul keycodes.
 * Unlike dynamically assigned keymaps, nativeScanCode remains meaningful to
 * Qt/GTK Fcitx modules and Wine XIM. Never reads input or hardware devices.
 */
#define _GNU_SOURCE
#include <assert.h>
#include <linux/input-event-codes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include <X11/Xlib.h>
#include <X11/extensions/XTest.h>
#include <xkbcommon/xkbcommon.h>
#include "virtual-keyboard-client.h"

static struct wl_display *display;
static struct wl_seat *seat;
static struct zwp_virtual_keyboard_manager_v1 *manager;
static struct zwp_virtual_keyboard_v1 *keyboard;
static struct xkb_state *state;
static unsigned delay_ms = 35;
static Display *physical_display;

static void global(void *data, struct wl_registry *registry, uint32_t name,
                   const char *interface, uint32_t version) {
    if (!strcmp(interface, "wl_seat") && !seat)
        seat = wl_registry_bind(registry, name, &wl_seat_interface, 1);
    if (!strcmp(interface, "zwp_virtual_keyboard_manager_v1"))
        manager = wl_registry_bind(registry, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
}
static void removed(void *data, struct wl_registry *registry, uint32_t name) {}
static const struct wl_registry_listener listener = {global, removed};

static void key(unsigned code, int down) {
    if (physical_display) {
        XTestFakeKeyEvent(physical_display, code + 8, down, 0);
        XFlush(physical_display);
        return;
    }
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    uint32_t ms = now.tv_sec * 1000ull + now.tv_nsec / 1000000;
    xkb_state_update_key(state, code + 8, down ? XKB_KEY_DOWN : XKB_KEY_UP);
    zwp_virtual_keyboard_v1_modifiers(keyboard,
        xkb_state_serialize_mods(state, XKB_STATE_MODS_DEPRESSED),
        xkb_state_serialize_mods(state, XKB_STATE_MODS_LATCHED),
        xkb_state_serialize_mods(state, XKB_STATE_MODS_LOCKED),
        xkb_state_serialize_layout(state, XKB_STATE_LAYOUT_EFFECTIVE));
    zwp_virtual_keyboard_v1_key(keyboard, ms, code, down);
    wl_display_flush(display);
}

static unsigned named(const char *name) {
    if (!strcasecmp(name, "space")) return KEY_SPACE;
    if (!strcasecmp(name, "Return")) return KEY_ENTER;
    if (!strcasecmp(name, "BackSpace")) return KEY_BACKSPACE;
    if (!strcasecmp(name, "Hangul")) return KEY_RIGHTALT;
    if (!strcasecmp(name, "ctrl")) return KEY_LEFTCTRL;
    if (!strcasecmp(name, "shift")) return KEY_LEFTSHIFT;
    if (!strcasecmp(name, "alt")) return KEY_LEFTALT;
    if (!strcasecmp(name, "logo") || !strcasecmp(name, "super")) return KEY_LEFTMETA;
    if (!strcasecmp(name, "Escape")) return KEY_ESC;
    fprintf(stderr, "Unsupported test key: %s\n", name); exit(2);
}

static void tap(unsigned code) {
    key(code, 1); usleep(8000); key(code, 0); usleep(delay_ms * 1000);
}

static void text(const char *value) {
    static const unsigned letters[] = {
        KEY_A,KEY_B,KEY_C,KEY_D,KEY_E,KEY_F,KEY_G,KEY_H,KEY_I,KEY_J,KEY_K,KEY_L,KEY_M,
        KEY_N,KEY_O,KEY_P,KEY_Q,KEY_R,KEY_S,KEY_T,KEY_U,KEY_V,KEY_W,KEY_X,KEY_Y,KEY_Z};
    for (const unsigned char *p=(const unsigned char*)value; *p; p++) {
        if (*p >= 'a' && *p <= 'z') tap(letters[*p-'a']);
        else if (*p >= 'A' && *p <= 'Z') {
            key(KEY_LEFTSHIFT,1); tap(letters[*p-'A']); key(KEY_LEFTSHIFT,0);
        } else if (*p == ' ') tap(KEY_SPACE);
        else if (*p == '\n') tap(KEY_ENTER);
        else { fprintf(stderr,"Only test ASCII letters are accepted\n"); exit(2); }
    }
}

int main(int argc, char **argv) {
    struct xkb_context *context = NULL;
    struct xkb_keymap *map = NULL;
    const char *physical_name = getenv("ISP_TEST_PHYSICAL_XDISPLAY");
    if (physical_name) {
        physical_display = XOpenDisplay(physical_name);
        assert(physical_display);
        goto send_keys;
    }
    display = wl_display_connect(NULL); assert(display);
    struct wl_registry *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &listener, NULL);
    wl_display_roundtrip(display); assert(manager && seat);
    context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    struct xkb_rule_names names = {.layout="us", .options="korean:ralt_hangul,korean:rctrl_hanja"};
    map = xkb_keymap_new_from_names(context, &names, XKB_KEYMAP_COMPILE_NO_FLAGS);
    assert(map); state = xkb_state_new(map);
    char *description = xkb_keymap_get_as_string(map, XKB_KEYMAP_FORMAT_TEXT_V1);
    size_t length = strlen(description)+1;
    int fd = memfd_create("isp-test-us-keymap", MFD_CLOEXEC); assert(fd >= 0);
    assert(write(fd, description, length) == (ssize_t)length);
    keyboard = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(manager, seat);
    zwp_virtual_keyboard_v1_keymap(keyboard, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, length);
    wl_display_roundtrip(display); close(fd); free(description);
send_keys:
    for (int i=1; i<argc; i++) {
        if (!strcmp(argv[i], "-d") && i+1<argc) delay_ms = strtoul(argv[++i],NULL,10);
        else if (!strcmp(argv[i], "-k") && i+1<argc) tap(named(argv[++i]));
        else if (!strcmp(argv[i], "-M") && i+1<argc) key(named(argv[++i]),1);
        else if (!strcmp(argv[i], "-m") && i+1<argc) key(named(argv[++i]),0);
        else text(argv[i]);
    }
    if (physical_display) {
        XSync(physical_display, False);
        XCloseDisplay(physical_display);
        return 0;
    }
    zwp_virtual_keyboard_v1_modifiers(keyboard,0,0,0,0);
    zwp_virtual_keyboard_v1_destroy(keyboard);
    wl_display_roundtrip(display);
    wl_display_disconnect(display);
    xkb_state_unref(state); xkb_keymap_unref(map); xkb_context_unref(context);
    return 0;
}
