/* LD_PRELOAD nur für LiFlows Aufnahmeprozess (GStreamers pipewiresrc). Zwei Dinge, die pipewiresrc nicht kann:
 * 1. Nennt die Aufnahme keine Obergrenze der Bildrate, hängen wir maxFramerate 0/0 an. Das schaltet mutters Begrenzer ab,
 *    der sonst durch Zeitzittern rund ein Viertel der Bilder verwirft.
 * 2. Mauszeiger getrennt vom Bild: Wir fordern SPA_META_Cursor an und schreiben Ort und Bild des Zeigers nach
 *    $LIFLOW_ZEIGER ("P t x y", "B t nr breite hoehe hotx hoty format" + Datei .nr.raw, "W t" = weg; t = CLOCK_MONOTONIC in µs).
 *    Puffer, die nur eine Zeigerbewegung melden, gehen sofort zurück, GStreamer sieht sie nie.
 * 3. Bei Fenstern ist das Bild so groß wie der Bildschirm, der Ausschnitt steht in SPA_META_VideoCrop. Wir schreiben ihn als
 *    "G t x y breite hoehe" mit und
 *    melden GStreamer stattdessen das volle Bild, sonst streckt es den Ausschnitt auf die volle Größe.
 * Bauen: siehe zusatz/bauen.sh */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <pipewire/pipewire.h>
#include <spa/param/param.h>
#include <spa/param/buffers.h>
#include <spa/param/format.h>
#include <spa/pod/builder.h>
#include <spa/pod/iter.h>
#include <spa/buffer/meta.h>

#define CURSOR_GROESSE(b, h) (sizeof(struct spa_meta_cursor) + sizeof(struct spa_meta_bitmap) + (b) * (h) * 4)
static struct pw_stream *video;
static FILE *datei;
static int bilder;
static void *hole(const char *name) {
    void *f = dlsym(RTLD_NEXT, name);
    if (!f) f = dlsym(dlopen("libpipewire-0.3.so.0", RTLD_LAZY), name);
    return f;
}

static const struct spa_pod *anpassen(const struct spa_pod *p, int *ist_video) {
    const struct spa_pod_object *o = (const struct spa_pod_object *)p;
    const struct spa_pod_prop *e;
    int v = 0;
    if (!p || p->type != SPA_TYPE_Object || o->body.type != SPA_TYPE_OBJECT_Format) return p;
    SPA_POD_OBJECT_FOREACH(o, e) {
        if (e->key == SPA_FORMAT_VIDEO_maxFramerate) { *ist_video = 1; return p; }
        if (e->key >= SPA_FORMAT_VIDEO_format && e->key < 0x30000) v = 1;
    }
    if (!v) return p;
    *ist_video = 1;
    uint32_t alt = SPA_ROUND_UP_N(SPA_POD_SIZE(p), 8);
    uint32_t *n = calloc(1, alt + 24), *q = n + alt / 4;   /* bleibt bis Prozessende */
    memcpy(n, p, SPA_POD_SIZE(p));
    n[0] = alt + 24 - 8;
    q[0] = SPA_FORMAT_VIDEO_maxFramerate; q[2] = 8; q[3] = SPA_TYPE_Fraction;
    return (const struct spa_pod *)n;
}

int pw_stream_connect(struct pw_stream *s, enum pw_direction r, uint32_t ziel, enum pw_stream_flags f,
                      const struct spa_pod **params, uint32_t n) {
    static __typeof__(pw_stream_connect) *echt;
    if (!echt) echt = hole("pw_stream_connect");
    const struct spa_pod *neu[n ? n : 1];
    int v = 0;
    for (uint32_t i = 0; i < n; i++) neu[i] = anpassen(params[i], &v);
    const char *pfad = getenv("LIFLOW_ZEIGER");
    if (v && pfad && !video) { video = s; datei = fopen(pfad, "w"); if (datei) setlinebuf(datei); }
    return echt(s, r, ziel, f, neu, n);
}

int pw_stream_update_params(struct pw_stream *s, const struct spa_pod **params, uint32_t n) {
    static __typeof__(pw_stream_update_params) *echt;
    if (!echt) echt = hole("pw_stream_update_params");
    if (s != video || !n) return echt(s, params, n);
    uint8_t puffer[512];
    struct spa_pod_builder b = SPA_POD_BUILDER_INIT(puffer, sizeof(puffer));
    const struct spa_pod *neu[n + 1];
    memcpy(neu, params, n * sizeof(*params));
    neu[n] = spa_pod_builder_add_object(&b, SPA_TYPE_OBJECT_ParamMeta, SPA_PARAM_Meta,
        SPA_PARAM_META_type, SPA_POD_Id(SPA_META_Cursor),
        SPA_PARAM_META_size, SPA_POD_CHOICE_RANGE_Int(CURSOR_GROESSE(384, 384), CURSOR_GROESSE(1, 1), CURSOR_GROESSE(1024, 1024)));
    return echt(s, neu, n + 1);
}

static void zeiger(struct spa_buffer *sb) {
    static int32_t lx = -99999, ly;
    struct spa_meta_cursor *c = spa_buffer_find_meta_data(sb, SPA_META_Cursor, sizeof(*c));
    struct timespec ts;
    if (!c || !datei) return;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    long long t = ts.tv_sec * 1000000LL + ts.tv_nsec / 1000;
    if (!spa_meta_cursor_is_valid(c)) {
        if (lx != -99999) { fprintf(datei, "W %lld\n", t); lx = -99999; }
        return;
    }
    if (c->bitmap_offset >= sizeof(*c)) {
        struct spa_meta_bitmap *m = SPA_PTROFF(c, c->bitmap_offset, struct spa_meta_bitmap);
        if (spa_meta_bitmap_is_valid(m) && m->size.width && m->size.width <= 1024 && m->size.height <= 1024 && m->offset) {
            char name[4096];
            snprintf(name, sizeof(name), "%s.%d.raw", getenv("LIFLOW_ZEIGER"), ++bilder);
            FILE *f = fopen(name, "w");
            if (f) {
                for (uint32_t y = 0; y < m->size.height; y++)
                    fwrite(SPA_PTROFF(m, m->offset + y * m->stride, void), 4, m->size.width, f);
                fclose(f);
                fprintf(datei, "B %lld %d %u %u %d %d %u\n", t, bilder, m->size.width, m->size.height,
                        c->hotspot.x, c->hotspot.y, m->format);
            }
        }
    }
    if (c->position.x != lx || c->position.y != ly) {
        lx = c->position.x; ly = c->position.y;
        fprintf(datei, "P %lld %d %d\n", t, lx, ly);
    }
}

static uint32_t voll_b, voll_h;                                /* ausgehandelte Bildgröße */
static const struct pw_stream_events *echte_events;
static void param_geaendert(void *daten, uint32_t id, const struct spa_pod *p) {
    const struct spa_pod_prop *e;
    struct spa_rectangle g;
    if (id == SPA_PARAM_Format && p && (e = spa_pod_find_prop(p, NULL, SPA_FORMAT_VIDEO_size))) {
        uint32_t n, wahl;
        const struct spa_pod *w = spa_pod_get_values(&e->value, &n, &wahl);     /* kann als Auswahl verpackt sein */
        if (n && spa_pod_get_rectangle(w, &g) == 0) { voll_b = g.width; voll_h = g.height; }
    }
    if (echte_events->param_changed) echte_events->param_changed(daten, id, p);
}

void pw_stream_add_listener(struct pw_stream *s, struct spa_hook *h, const struct pw_stream_events *ev, void *daten) {
    static __typeof__(pw_stream_add_listener) *echt;
    static struct pw_stream_events neu;
    if (!echt) echt = hole("pw_stream_add_listener");
    if (echte_events && echte_events != ev) { echt(s, h, ev, daten); return; }
    echte_events = ev;
    neu = *ev;
    neu.param_changed = param_geaendert;
    echt(s, h, &neu, daten);
}

static void ausschnitt(struct spa_buffer *sb) {
    static struct spa_region alt;
    struct spa_meta_region *r = spa_buffer_find_meta_data(sb, SPA_META_VideoCrop, sizeof(*r));
    struct timespec ts;
    if (!r || !spa_meta_region_is_valid(r)) return;
    if (datei && memcmp(&alt, &r->region, sizeof(alt))) {
        alt = r->region;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        fprintf(datei, "G %lld %d %d %u %u\n", ts.tv_sec * 1000000LL + ts.tv_nsec / 1000,
                alt.position.x, alt.position.y, alt.size.width, alt.size.height);
    }
    if (voll_b) r->region = SPA_REGION(0, 0, voll_b, voll_h);
}

struct pw_buffer *pw_stream_dequeue_buffer(struct pw_stream *s) {
    static __typeof__(pw_stream_dequeue_buffer) *echt;
    static __typeof__(pw_stream_queue_buffer) *zurueck;
    if (!echt) { echt = hole("pw_stream_dequeue_buffer"); zurueck = hole("pw_stream_queue_buffer"); }
    for (;;) {
        struct pw_buffer *b = echt(s);
        if (!b || s != video) return b;
        zeiger(b->buffer);
        if (b->buffer->n_datas && (b->buffer->datas[0].chunk->flags & SPA_CHUNK_FLAG_CORRUPTED)) { zurueck(s, b); continue; }
        ausschnitt(b->buffer);
        return b;
    }
}

__attribute__((destructor)) static void ende(void) { if (datei) fclose(datei); }
