#ifndef PPC_STATIC_STATE_TYPES_H
#define PPC_STATIC_STATE_TYPES_H

typedef struct StateChoice { int common; } case { void first; int second; } const StateChoice;
typedef struct StateEnum {} enum { first, second } const StateEnum;
typedef struct StatePointer {} nullptr { int *first; } const StatePointer;
typedef struct StateUnion {} union { int first; double second; } const StateUnion;
typedef struct StateDefault {} case { default void origin; void other; } const StateDefault;
typedef struct StateEmpty {} case {} const StateEmpty;

extern StateChoice.second shared_choice;
extern StateChoice.first choices[2];
extern volatile StateChoice.second volatile_choice;
int opaque_size(void);
void *opaque_ptr(int index);
int state_check(void);

#endif
