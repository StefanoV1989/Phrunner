#ifndef TENSEKAI_ZEND_EPOCH_H
#define TENSEKAI_ZEND_EPOCH_H
/* Experimental private-Zend-heap candidate. Call only from the owning
 * Fixed32 thread, with the indicated TSRM world selected. */
typedef struct pr_zend_epoch pr_zend_epoch;
int pr_zend_epoch_available(void);
pr_zend_epoch *pr_zend_epoch_arm(int id);
void pr_zend_epoch_disarm(void);
int pr_zend_epoch_capture(pr_zend_epoch *world);
int pr_zend_epoch_restore(pr_zend_epoch *world);
void pr_zend_epoch_unseal(pr_zend_epoch *world);
void pr_zend_epoch_destroy(pr_zend_epoch *world);
#endif
