#ifndef PPC_OPEN_MULTIMETHOD_TYPES_H
#define PPC_OPEN_MULTIMETHOD_TYPES_H

typedef struct MultiColor { int id; } enum { red } MultiColor;
typedef struct MultiShape { int id; } case { void point; } MultiShape;
typedef struct MultiKind {} enum { one } const MultiKind;

int cross<MultiColor *left, MultiShape *right>(int bias) = 0;
int repeated<MultiColor *left, MultiColor *right>(void) = 0;
int mixed<MultiColor *left, MultiKind *right>(void) = 0;
int triple<MultiColor *left, MultiKind *middle, MultiShape *right>(void) = 0;
int blue_index(void);
int green_index(void);
int box_index(void);
int circle_index(void);
int known_cross(void);
int check_payload(void);

#endif
