#ifndef XSYSTEM4_MAINEX_V12_H
#define XSYSTEM4_MAINEX_V12_H
#include <stdint.h>
struct ex;
// Ownership is transferred to the reader registry.
int mainex_v12_register(struct ex *ex);
int mainex_v12_register_at(int preferred_id, struct ex *ex);
void mainex_v12_unregister(int id);
void mainex_v12_unregister_activity(int id);
const struct ex *mainex_v12_get_file(void);
uint64_t mainex_v12_get_generation(void);
#endif
