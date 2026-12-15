#!/usr/bin/env python3
"""Apply only to disposable, pinned PHP 8.5.13 ZTS experiment sources."""
import pathlib, sys
root=pathlib.Path(sys.argv[1])
p=root/'TSRM/TSRM.c';s=p.read_text()
marker='/* fetches the requested resource for the current thread */'
assert s.count(marker)==1
code=r'''
/* Experimental standalone harness only. Not part of Saker's installed SDK.
 * Up to 32 additional TSRM resource sets, pinned to one OS thread. No PHP call may
 * be active on the C driver stack while selecting another set. No arbitrary
 * pointer input, no migration, no dynamic extension/TSRM registration.
 * The allocator, executor, and module resources are constructed normally,
 * not memcpy'd from an already live request. External library TLS and
 * process-global side effects are NOT virtualized by this experiment. */
static TSRM_TLS tsrm_tls_entry *probe_root;
enum { SAKER_TSRM_CAPACITY = 32 };
static TSRM_TLS tsrm_tls_entry *probe_slots[SAKER_TSRM_CAPACITY];
static TSRM_TLS int probe_resource_count;

TSRM_API int saker_tsrm_probe_create(int slot)
{
    if (slot < 0 || slot >= SAKER_TSRM_CAPACITY || probe_slots[slot] ||
        !tsrm_tls_get()) return 0;
    if (!probe_root) {
        probe_root = tsrm_tls_get();
        probe_resource_count = id_count;
    }
    if (tsrm_tls_get() != probe_root || id_count != probe_resource_count)
        return 0;
    tsrm_mutex_lock(tsmm_mutex);
    allocate_new_resource(&probe_slots[slot], tsrm_thread_id());
    set_thread_local_storage_resource_to(probe_root);
    tsrm_mutex_unlock(tsmm_mutex);
    return 1;
}

TSRM_API int saker_tsrm_probe_select(int slot)
{
    tsrm_tls_entry *current = tsrm_tls_get();
    if (!probe_root || !current || id_count != probe_resource_count) return 0;
    int known = current == probe_root;
    for (int i = 0; i < SAKER_TSRM_CAPACITY && !known; i++)
        known = current == probe_slots[i];
    if (!known) return 0;
    if (slot == -1) {
        set_thread_local_storage_resource_to(probe_root);
        return 1;
    }
    if (slot < 0 || slot >= SAKER_TSRM_CAPACITY || !probe_slots[slot]) return 0;
    set_thread_local_storage_resource_to(probe_slots[slot]);
    return 1;
}

TSRM_API int saker_tsrm_probe_destroy(int slot)
{
    if (slot < 0 || slot >= SAKER_TSRM_CAPACITY || !probe_slots[slot] ||
        tsrm_tls_get() != probe_root || id_count != probe_resource_count)
        return 0;
    tsrm_mutex_lock(tsmm_mutex);
    tsrm_tls_entry *entry = probe_slots[slot];
    set_thread_local_storage_resource_to(entry);
    ts_free_resources(entry);
    set_thread_local_storage_resource_to(probe_root);
    free(entry);
    probe_slots[slot] = NULL;
    tsrm_mutex_unlock(tsmm_mutex);
    int live = 0;
    for (int i = 0; i < SAKER_TSRM_CAPACITY; i++) live += probe_slots[i] != NULL;
    if (!live) {
        probe_root = NULL;
        probe_resource_count = 0;
    }
    return 1;
}
'''
p.write_text(s.replace(marker,code+'\n'+marker))
print('SAKER_TSRM_EXPERIMENT_PATCH_OK')
