#include "types.h"

Reference + { double *real; int **indirect; };
static double real_data = 2.5;
static int number = 11;
static int *number_ptr = &number;
static Reference.real real_value = {4, &real_data};
static Reference.indirect indirect_value = {6, &number_ptr};

int deref<Reference.real *value>(void) { return value->label+(int)(*value->real*10); }
int deref<Reference.indirect *value>(void) { return value->label+**value->indirect; }
int pair_refs<Reference.number *left, Reference.indirect *right>(void) { return 702; }
int ref_checked<RefFlag.checked *flag, Reference.real *value>(void) { return 900; }
Reference *real_ptr(void) { return &real_value; }
Reference *indirect_ptr(void) { return &indirect_value; }
int real_index(void) { return get_subtype_index(Reference.real); }
int indirect_index(void) { return get_subtype_index(Reference.indirect); }
