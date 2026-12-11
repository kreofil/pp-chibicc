#ifndef PPC_OPEN_UNION_TYPES_H
#define PPC_OPEN_UNION_TYPES_H

typedef struct ValuePoint { int x, y; } ValuePoint;
typedef struct ValueStorage { long double first, second; } ValueStorage;
#ifndef VALUE_STORAGE
#define VALUE_STORAGE sizeof(32, 16)
#endif
typedef struct Value { int label; } union VALUE_STORAGE { int number; } Value;
typedef struct ValueMode {} enum { active } ValueMode;
typedef struct ValueView {} case { void clear; } const ValueView;
typedef struct ValueLink {} nullptr { int *tag; } const ValueLink;

int value_code<Value *value>(void) = 0;
int value_pair<Value *left, Value *right>(void) = 0;
int value_mode<Value *value, ValueMode *mode>(int bias) = 0;
int value_view<Value *value, ValueView *view>(void) = 0;
int value_link<ValueView *view, Value *value, ValueLink *link>(void) = 0;
Value *point_ptr(void);
Value *text_ptr(void);
Value *real_ptr(void);
Value *numbers_ptr(void);
int point_index(void);
int text_index(void);
int real_index(void);
int numbers_index(void);

#endif
