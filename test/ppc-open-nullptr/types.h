#ifndef PPC_OPEN_NULLPTR_TYPES_H
#define PPC_OPEN_NULLPTR_TYPES_H

typedef struct RefPoint { int x, y; } RefPoint;
typedef struct Reference { int label; } nullptr { int *number; } Reference;
typedef struct RefMode {} enum { active } RefMode;
typedef struct RefFlag {} case { void checked; } const RefFlag;

int deref<Reference *value>(void) = 0;
int pair_refs<Reference *left, Reference *right>(void) = 0;
int ref_mode<Reference *value, RefMode *mode>(int bias) = 0;
int ref_checked<RefFlag *flag, Reference *value>(void) = 0;
Reference *point_ptr(void);
Reference *text_ptr(void);
Reference *real_ptr(void);
Reference *indirect_ptr(void);
int point_index(void);
int text_index(void);
int real_index(void);
int indirect_index(void);

#endif
