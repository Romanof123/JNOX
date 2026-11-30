#include <jnox/task_policy.h>
#include "../../examples/native-task-policy/worker.h"

/* The first job completes normally. The second does finite work without
 * reporting completion. Exit 26 would expose an unenforced watchdog. */
void omit_entry(void)
{
    if (jnox_task_complete() != 0) {
        (void)jnox_task_exit(99);
        return;
    }
    calculate(100000000);
    (void)jnox_task_exit(26);
}

/* Another task in this same C address space remains eligible after expiry. */
void sibling_entry(void)
{
    for (unsigned job = 0; job < 7; ++job) {
        if (jnox_task_complete() != 0) {
            (void)jnox_task_exit(99);
            return;
        }
    }
    (void)jnox_task_exit(28);
}

int main(void) { omit_entry(); return 99; }
