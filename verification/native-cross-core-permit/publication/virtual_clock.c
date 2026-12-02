/* Local measurement for the pinned QEMU 6.2 ELF. This read-only QOM property
 * calls the same clock accessor as target/arm/helper.c:gt_get_countervalue.
 * The exported QOM symbols are private to this QEMU build, outside the stable
 * plugin API. No vCPU callback, clock setter or guest code is installed. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef struct Object Object;
typedef struct ObjectProperty ObjectProperty;
typedef struct Visitor Visitor;
typedef struct Error Error;
typedef struct qemu_info_t qemu_info_t;
typedef void Accessor(Object *, Visitor *, const char *, void *, Error **);
typedef void Release(Object *, const char *, void *);
extern Object *object_get_root(void);
extern ObjectProperty *object_property_add(Object *, const char *, const char *,
                                           Accessor *, Accessor *, Release *, void *);
extern int64_t qemu_clock_get_ns(int);
extern bool visit_type_uint64(Visitor *, const char *, uint64_t *, Error **);

int qemu_plugin_version = 1;

static void read_virtual_ns(Object *obj, Visitor *v, const char *name,
                            void *opaque, Error **errp)
{
    uint64_t value = qemu_clock_get_ns(1); /* QEMU_CLOCK_VIRTUAL */
    (void)obj;
    (void)opaque;
    visit_type_uint64(v, name, &value, errp);
}

int qemu_plugin_install(uint64_t id, const qemu_info_t *info, int argc, char **argv)
{
    (void)id;
    (void)info;
    (void)argc;
    (void)argv;
    object_property_add(object_get_root(), "permit-observer-virtual-ns", "uint64",
                        read_virtual_ns, NULL, NULL, NULL);
    return 0;
}
