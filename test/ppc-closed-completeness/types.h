#ifndef PPC_CLOSED_COMPLETENESS_TYPES_H
#define PPC_CLOSED_COMPLETENESS_TYPES_H

typedef struct RequiredLeft {} case { default void origin; void one; } const RequiredLeft;
typedef struct RequiredRight {} enum { one, two } const RequiredRight;
int required_pair<RequiredLeft *left, RequiredRight *right>(void) = 0;

#endif
