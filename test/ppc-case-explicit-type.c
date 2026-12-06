#include <stdio.h>
#define CHECK(x) do { if (!(x)) { printf("explicit case type failure: %d\n", __LINE__); return 1; } } while (0)
typedef struct Tags {} case { void a,b,c; void x,y,z; } Tags;
Tags + { void d,e,f; void g,i,k; };
typedef void Empty;
typedef struct Named { int common; } case {
  default void unknown;
  void first,second;
  Empty alias;
  int number;
  int *pointer;
  struct { int x; } record;
  union { int x; double y; } either;
} const Named;
typedef struct EnumTags {} enum { one,two } EnumTags;
EnumTags + { three,four };
int tag_kind<Tags *p>() { return 0; }
int tag_kind<Tags.a *p>() { return 1; }
int tag_kind<Tags.k *p>() { return 2; }
int named_kind<Named *p>() { return p->common; }
int named_kind<Named.first *p>() { return p->common+1; }
int main(void) {
  Tags.a a; Tags.k k;
  CHECK(sizeof(a)==sizeof(Tags) && sizeof(k)==sizeof(Tags));
  CHECK(get_spec_size(Tags)==13);
  CHECK(tag_kind<&a>()==1 && tag_kind<&k>()==2);
  Named.unknown zero={3}; Named.first first={5};
  CHECK(sizeof(first)==sizeof(zero) && sizeof(first)==sizeof(Named));
  CHECK(named_kind<&zero>()==3 && named_kind<&first>()==6);
  Named.number number={0,7}; CHECK(number.number==7);
  CHECK(get_spec_size(Named)==8);
  EnumTags value=EnumTags.one; value=EnumTags.four;
  EnumTags.four fourth;
  CHECK(get_spec_var_index(&value)==get_spec_var_index(&fourth));
  puts("PPC explicit case types OK");
  return 0;
}
