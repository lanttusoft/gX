/*
   The MIT License (MIT)

   Copyright (c) 2016 - 2019 Syoyo Fujita and many contributors.

   Permission is hereby granted, free of charge, to any person obtaining a copy
   of this software and associated documentation files (the "Software"), to deal
   in the Software without restriction, including without limitation the rights
   to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
   copies of the Software, and to permit persons to whom the Software is
   furnished to do so, subject to the following conditions:

   The above copyright notice and this permission notice shall be included in
   all copies or substantial portions of the Software.

   THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
   IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
   FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
   AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
   LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
   OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
   THE SOFTWARE.
   */
#ifndef TINOBJ_LOADER_C_H_
#define TINOBJ_LOADER_C_H_

/* @todo { Remove stddef dependency. unsigned int? } ---> RAY: DONE. */
//#include <stddef.h>

typedef struct {
  char *name;

  float ambient[3];
  float diffuse[3];
  float specular[3];
  float transmittance[3];
  float emission[3];
  float shininess;
  float ior;      /* index of refraction */
  float dissolve; /* 1 == opaque; 0 == fully transparent */
  /* illumination model (see http://www.fileformat.info/format/material/) */
  int illum;

  int pad0;

  char *ambient_texname;            /* map_Ka */
  char *diffuse_texname;            /* map_Kd */
  char *specular_texname;           /* map_Ks */
  char *specular_highlight_texname; /* map_Ns */
  char *bump_texname;               /* map_bump, bump */
  char *displacement_texname;       /* disp */
  char *alpha_texname;              /* map_d */
} tinyobj_material_t;

typedef struct {
  char *name; /* group name or object name. */
  unsigned int face_offset;
  unsigned int length;
  //ai: GX-I175 — emitted face offsets, not source polygon offsets.
  /* offsets in emitted attrib face records (triangles when triangulating). */
  unsigned int emitted_face_offset;
  unsigned int emitted_face_length;
} tinyobj_shape_t;

typedef struct { int v_idx, vt_idx, vn_idx; } tinyobj_vertex_index_t;

typedef struct {
  unsigned int num_vertices;
  unsigned int num_normals;
  unsigned int num_texcoords;
  unsigned int num_faces;
  unsigned int num_face_num_verts;

  int pad0;

  float *vertices;
  float *normals;
  float *texcoords;
  tinyobj_vertex_index_t *faces;
  int *face_num_verts;
  int *material_ids;
} tinyobj_attrib_t;


#define TINYOBJ_FLAG_TRIANGULATE (1 << 0)
//ai: GX-I175 — async geometry parsing must not open mtllib from the worker's CWD.
#define TINYOBJ_FLAG_NO_MTL (1 << 1)

/* Omitted optional index; explicit INT_MIN is rejected as BAD. */
#define TINYOBJ_INVALID_INDEX (0x80000000)
/* Explicit but unresolvable index; consumers must reject it. */
#define TINYOBJ_BAD_INDEX (0x7FFFFFFF)

#define TINYOBJ_SUCCESS (0)
#define TINYOBJ_ERROR_EMPTY (-1)
#define TINYOBJ_ERROR_INVALID_PARAMETER (-2)
#define TINYOBJ_ERROR_FILE_OPERATION (-3)
#define TINYOBJ_ERROR_OUT_OF_MEMORY (-4)

/* Parse wavefront .obj(.obj string data is expanded to linear char array `buf')
 * flags are combination of TINYOBJ_FLAG_***
 * Returns TINYOBJ_SUCCESS if things goes well.
 * Returns TINYOBJ_ERR_*** when there is an error.
 */
extern int tinyobj_parse_obj(tinyobj_attrib_t *attrib, tinyobj_shape_t **shapes,
                             unsigned int *num_shapes, tinyobj_material_t **materials,
                             unsigned int *num_materials, const char *buf, unsigned int len,
                             unsigned int flags);
extern int tinyobj_parse_mtl_file(tinyobj_material_t **materials_out,
                                  unsigned int *num_materials_out,
                                  const char *filename);

extern void tinyobj_attrib_init(tinyobj_attrib_t *attrib);
extern void tinyobj_attrib_free(tinyobj_attrib_t *attrib);
extern void tinyobj_shapes_free(tinyobj_shape_t *shapes, unsigned int num_shapes);
extern void tinyobj_materials_free(tinyobj_material_t *materials,
                                   unsigned int num_materials);

#ifdef TINYOBJ_LOADER_C_IMPLEMENTATION
#include <stdio.h>
#include <assert.h>
#include <string.h>
#include <errno.h>
#include <limits.h>

#if defined(TINYOBJ_MALLOC) && defined(TINYOBJ_REALLOC) && defined(TINYOBJ_CALLOC) && defined(TINYOBJ_FREE)
/* ok */
#elif !defined(TINYOBJ_MALLOC) && !defined(TINYOBJ_REALLOC) && !defined(TINYOBJ_CALLOC) && !defined(TINYOBJ_FREE)
/* ok */
#else
#error "Must define all or none of TINYOBJ_MALLOC, TINYOBJ_REALLOC, TINYOBJ_CALLOC and TINYOBJ_FREE."
#endif

#ifndef TINYOBJ_MALLOC
#include <stdlib.h>
#include <limits.h>
#define TINYOBJ_MALLOC malloc
#define TINYOBJ_REALLOC realloc
#define TINYOBJ_CALLOC calloc
#define TINYOBJ_FREE free
#endif

#define TINYOBJ_MAX_FACES_PER_F_LINE (16)

#define IS_SPACE(x) (((x) == ' ') || ((x) == '\t'))
#define IS_DIGIT(x) ((unsigned int)((x) - '0') < (unsigned int)(10))
#define IS_NEW_LINE(x) (((x) == '\r') || ((x) == '\n') || ((x) == '\0'))

static void skip_space(const char **token) {
  while ((*token)[0] == ' ' || (*token)[0] == '\t') {
    (*token)++;
  }
}

static void skip_space_and_cr(const char **token) {
  while ((*token)[0] == ' ' || (*token)[0] == '\t' || (*token)[0] == '\r') {
    (*token)++;
  }
}

static int until_space(const char *token) {
  const char *p = token;
  while (p[0] != '\0' && p[0] != ' ' && p[0] != '\t' && p[0] != '\r') {
    p++;
  }

  return (int)(p - token);
}

static unsigned int length_until_newline(const char *token, unsigned int n) {
  unsigned int len = 0;

  /* Assume token[n-1] = '\0'. An empty span has no name bytes. */
  if (n == 0) return 0;
  for (len = 0; len + 1 < n; len++) {
    if (token[len] == '\n') {
      break;
    }
    if ((token[len] == '\r') && ((len + 2 < n) && (token[len + 1] != '\n'))) {
      break;
    }
  }

  return len;
}

static unsigned int length_until_line_feed(const char *token, unsigned int n) {
  unsigned int len = 0;

  /* Assume token[n-1] = '\0' */
  for (len = 0; len < n; len++) {
    if ((token[len] == '\n') || (token[len] == '\r')) {
      break;
    }
  }

  return len;
}

/* http://stackoverflow.com/questions/5710091/how-does-atoi-function-in-c-work
*/
static int my_atoi(const char *c) {
  unsigned long value = 0;
  int sign = 1;
  if (*c == '+' || *c == '-') {
    if (*c == '-') sign = -1;
    c++;
  }
  while (((*c) >= '0') && ((*c) <= '9')) { /* isdigit(*c) */
    unsigned int digit = (unsigned int)(*c - '0');
    if (value > ((unsigned long)INT_MAX - digit) / 10)
      return (int)TINYOBJ_BAD_INDEX;
    value = value * 10 + digit;
    c++;
  }
  if (sign < 0) {
    if (value >= (unsigned long)INT_MAX + 1) return (int)TINYOBJ_BAD_INDEX;
    return -(int)value;
  }
  if (value > (unsigned long)INT_MAX) return (int)TINYOBJ_BAD_INDEX;
  return (int)value;
}

/* Make index zero-base, and also support relative index. */
static int fixIndex(int idx, unsigned int n) {
  if (idx > 0) {
    if ((unsigned int)idx > n) return (int)TINYOBJ_BAD_INDEX;
    return idx - 1;
  }
  /* Preserve an omitted optional index; explicit zero/INT_MIN are invalid. */
  if (idx == (int)TINYOBJ_INVALID_INDEX) return (int)TINYOBJ_INVALID_INDEX;
  if (idx == INT_MIN || idx == 0) return (int)TINYOBJ_BAD_INDEX;
  if ((unsigned int)(-idx) > n) return (int)TINYOBJ_BAD_INDEX;
  return (int)n + idx; /* negative value = relative */
}

/* Parse raw triples: i, i/j/k, i//k, i/j */
static tinyobj_vertex_index_t parseRawTriple(const char **token) {
  tinyobj_vertex_index_t vi;
  vi.v_idx = (int)TINYOBJ_INVALID_INDEX;
  vi.vn_idx = (int)TINYOBJ_INVALID_INDEX;
  vi.vt_idx = (int)TINYOBJ_INVALID_INDEX;

  vi.v_idx = my_atoi((*token));
  while ((*token)[0] != '\0' && (*token)[0] != '/' && (*token)[0] != ' ' &&
         (*token)[0] != '\t' && (*token)[0] != '\r') {
    (*token)++;
  }
  if ((*token)[0] != '/') {
    return vi;
  }
  (*token)++;

  /* i//k */
  if ((*token)[0] == '/') {
    (*token)++;
    vi.vn_idx = my_atoi((*token));
    while ((*token)[0] != '\0' && (*token)[0] != '/' && (*token)[0] != ' ' &&
           (*token)[0] != '\t' && (*token)[0] != '\r') {
      (*token)++;
    }
    return vi;
  }

  /* i/j/k or i/j */
  vi.vt_idx = my_atoi((*token));
  while ((*token)[0] != '\0' && (*token)[0] != '/' && (*token)[0] != ' ' &&
         (*token)[0] != '\t' && (*token)[0] != '\r') {
    (*token)++;
  }
  if ((*token)[0] != '/') {
    return vi;
  }

  /* i/j/k */
  (*token)++; /* skip '/' */
  vi.vn_idx = my_atoi((*token));
  while ((*token)[0] != '\0' && (*token)[0] != '/' && (*token)[0] != ' ' &&
         (*token)[0] != '\t' && (*token)[0] != '\r') {
    (*token)++;
  }
  return vi;
}

static int parseInt(const char **token) {
  int i = 0;
  skip_space(token);
  i = my_atoi((*token));
  (*token) += until_space((*token));
  return i;
}

/*
 * Tries to parse a floating point number located at s.
 *
 * s_end should be a location in the string where reading should absolutely
 * stop. For example at the end of the string, to prevent buffer overflows.
 *
 * Parses the following EBNF grammar:
 *   sign    = "+" | "-" ;
 *   END     = ? anything not in digit ?
 *   digit   = "0" | "1" | "2" | "3" | "4" | "5" | "6" | "7" | "8" | "9" ;
 *   integer = [sign] , digit , {digit} ;
 *   decimal = integer , ["." , integer] ;
 *   float   = ( decimal , END ) | ( decimal , ("E" | "e") , integer , END ) ;
 *
 *  Valid strings are for example:
 *   -0  +3.1417e+2  -0.0E-3  1.0324  -1.41   11e2
 *
 * If the parsing is a success, result is set to the parsed value and true
 * is returned.
 *
 * The function is greedy and will parse until any of the following happens:
 *  - a non-conforming character is encountered.
 *  - s_end is reached.
 *
 * The following situations triggers a failure:
 *  - s >= s_end.
 *  - parse failure.
 */
static int tryParseDouble(const char *s, const char *s_end, double *result) {
  double mantissa = 0.0;
  /* This exponent is base 2 rather than 10.
   * However the exponent we parse is supposed to be one of ten,
   * thus we must take care to convert the exponent/and or the
   * mantissa to a * 2^E, where a is the mantissa and E is the
   * exponent.
   * To get the final double we will use ldexp, it requires the
   * exponent to be in base 2.
   */
  int exponent = 0;

  /* NOTE: THESE MUST BE DECLARED HERE SINCE WE ARE NOT ALLOWED
   * TO JUMP OVER DEFINITIONS.
   */
  char sign = '+';
  char exp_sign = '+';
  char const *curr = s;

  /* How many characters were read in a loop. */
  int read = 0;
  /* Tells whether a loop terminated due to reaching s_end. */
  int end_not_reached = 0;

  /*
     BEGIN PARSING.
     */

  if (s >= s_end) {
    return 0; /* fail */
  }

  /* Find out what sign we've got. */
  if (*curr == '+' || *curr == '-') {
    sign = *curr;
    curr++;
  } else if (IS_DIGIT(*curr)) { /* Pass through. */
  } else {
    goto fail;
  }

  /* Read the integer part. */
  end_not_reached = (curr != s_end);
  while (end_not_reached && IS_DIGIT(*curr)) {
    mantissa *= 10;
    mantissa += (int)(*curr - 0x30);
    curr++;
    read++;
    end_not_reached = (curr != s_end);
  }

  /* We must make sure we actually got something. */
  if (read == 0) goto fail;
  /* We allow numbers of form "#", "###" etc. */
  if (!end_not_reached) goto assemble;

  /* Read the decimal part. */
  if (*curr == '.') {
    curr++;
    read = 1;
    end_not_reached = (curr != s_end);
    while (end_not_reached && IS_DIGIT(*curr)) {
      /* pow(10.0, -read) */
      double frac_value = 1.0;
      int f;
      for (f = 0; f < read; f++) {
        frac_value *= 0.1;
      }
      mantissa += (int)(*curr - 0x30) * frac_value;
      read++;
      curr++;
      end_not_reached = (curr != s_end);
    }
  } else if (*curr == 'e' || *curr == 'E') {
  } else {
    goto assemble;
  }

  if (!end_not_reached) goto assemble;

  /* Read the exponent part. */
  if (*curr == 'e' || *curr == 'E') {
    curr++;
    /* Figure out if a sign is present and if it is. */
    end_not_reached = (curr != s_end);
    if (end_not_reached && (*curr == '+' || *curr == '-')) {
      exp_sign = *curr;
      curr++;
    } else if (IS_DIGIT(*curr)) { /* Pass through. */
    } else {
      /* Empty E is not allowed. */
      goto fail;
    }

    read = 0;
    end_not_reached = (curr != s_end);
    while (end_not_reached && IS_DIGIT(*curr)) {
      exponent *= 10;
      exponent += (int)(*curr - 0x30);
      curr++;
      read++;
      end_not_reached = (curr != s_end);
    }
    if (read == 0) goto fail;
  }

assemble :

  {
    double a = 1.0; /* = pow(5.0, exponent); */
    double b  = 1.0; /* = 2.0^exponent */
    int i;
    for (i = 0; i < exponent; i++) {
      a = a * 5.0;
    }

    for (i = 0; i < exponent; i++) {
      b = b * 2.0;
    }

    if (exp_sign == '-') {
      a = 1.0 / a;
      b = 1.0 / b;
    }

    *result =
      /* (sign == '+' ? 1 : -1) * ldexp(mantissa * pow(5.0, exponent),
         exponent); */
      (sign == '+' ? 1 : -1) * (mantissa * a * b);
  }

  return 1;
fail:
  return 0;
}

static float parseFloat(const char **token) {
  const char *end;
  double val = 0.0;
  float f = 0.0f;
  skip_space(token);
  end = (*token) + until_space((*token));
  val = 0.0;
  tryParseDouble((*token), end, &val);
  f = (float)(val);
  (*token) = end;
  return f;
}

static void parseFloat2(float *x, float *y, const char **token) {
  (*x) = parseFloat(token);
  (*y) = parseFloat(token);
}

static void parseFloat3(float *x, float *y, float *z, const char **token) {
  (*x) = parseFloat(token);
  (*y) = parseFloat(token);
  (*z) = parseFloat(token);
}

static unsigned int my_strnlen(const char *s, unsigned int n) {
    const char *p = (const char *)memchr(s, 0, n);
    return p ? (unsigned int)(p - s) : n;
}

static char *my_strdup(const char *s, unsigned int max_length) {
  char *d;
  unsigned int len;

  if (s == NULL) return NULL;

  /* Do not consider CRLF line ending(#19) */
  len = length_until_line_feed(s, max_length);
  /* len = strlen(s); */

  /* trim line ending and append '\0' */
  d = (char *)TINYOBJ_MALLOC(len + 1); /* + '\0' */
  if (!d) return NULL;
  memcpy(d, s, (unsigned int)(len));
  d[len] = '\0';

  return d;
}

static char *my_strndup(const char *s, unsigned int len) {
  char *d;
  unsigned int slen;

  if (s == NULL) return NULL;
  if (len == 0) return NULL;

  slen = my_strnlen(s, len);
  d = (char *)TINYOBJ_MALLOC(slen + 1); /* + '\0' */
  if (!d) {
    return NULL;
  }
  memcpy(d, s, slen);
  d[slen] = '\0';

  return d;
}

char *dynamic_fgets(char **buf, unsigned int *size, FILE *file) {
  char *offset;
  char *ret;
  unsigned int old_size;

  if (!(ret = fgets(*buf, (int)*size, file))) {
    return ret;
  }

  if (NULL != strchr(*buf, '\n')) {
    return ret;
  }

  do {
    char *grown;
    old_size = *size;
    if (*size > 0x7FFFFFFFu / 2u) {
      /*ai: GX-I175 — the size guard must not leak the current line buffer. */
      TINYOBJ_FREE(*buf);
      *buf = NULL;
      return NULL;
    }
    *size *= 2;
    grown = (char*)TINYOBJ_REALLOC(*buf, *size);
    if (!grown) {
      /*ai: GX-I175 — a failed growth must release the old line buffer. */
      TINYOBJ_FREE(*buf);
      *buf = NULL;
      return NULL;
    }
    *buf = grown;
    offset = &((*buf)[old_size - 1]);

    ret = fgets(offset, (int)(old_size + 1), file);
    if (ret == NULL) {
      if (ferror(file)) {
        TINYOBJ_FREE(*buf);
        *buf = NULL;
        return NULL;
      }
      /*ai: GX-I175 — EOF after a partial line still has a record to parse. */
      return *buf;
    }
  } while(NULL == strchr(*buf, '\n'));

  return ret;
}

static void initMaterial(tinyobj_material_t *material) {
  int i;
  material->name = NULL;
  material->ambient_texname = NULL;
  material->diffuse_texname = NULL;
  material->specular_texname = NULL;
  material->specular_highlight_texname = NULL;
  material->bump_texname = NULL;
  material->displacement_texname = NULL;
  material->alpha_texname = NULL;
  for (i = 0; i < 3; i++) {
    material->ambient[i] = 0.f;
    material->diffuse[i] = 0.f;
    material->specular[i] = 0.f;
    material->transmittance[i] = 0.f;
    material->emission[i] = 0.f;
  }
  material->illum = 0;
  material->dissolve = 1.f;
  material->shininess = 1.f;
  material->ior = 1.f;
}

/* Implementation of string to int hashtable */

#define HASH_TABLE_ERROR 1 
#define HASH_TABLE_SUCCESS 0

#define HASH_TABLE_DEFAULT_SIZE 10

typedef struct hash_table_entry_t
{
  unsigned long hash;
  int filled;
  int pad0;
  long value;

  struct hash_table_entry_t* next;
} hash_table_entry_t;

typedef struct
{
  unsigned long* hashes;
  hash_table_entry_t* entries;
  unsigned int capacity;
  unsigned int n;
} hash_table_t;

static unsigned long hash_djb2(const unsigned char* str)
{
  unsigned long hash = 5381;
  int c;

  while ((c = *str++)) {
    hash = ((hash << 5) + hash) + (unsigned long)(c);
  }

  return hash;
}

static int create_hash_table(unsigned int start_capacity, hash_table_t* hash_table)
{
  if (start_capacity < 1)
    start_capacity = HASH_TABLE_DEFAULT_SIZE;
  if ((size_t)start_capacity > ((size_t)-1)/sizeof(unsigned long) ||
      (size_t)start_capacity > ((size_t)-1)/sizeof(hash_table_entry_t))
    return 0;
  hash_table->hashes = (unsigned long*) TINYOBJ_MALLOC(start_capacity * sizeof(unsigned long));
  hash_table->entries = (hash_table_entry_t*) TINYOBJ_CALLOC(start_capacity, sizeof(hash_table_entry_t));
  hash_table->capacity = start_capacity;
  hash_table->n = 0;
  if (!hash_table->hashes || !hash_table->entries) {
    TINYOBJ_FREE(hash_table->entries);
    TINYOBJ_FREE(hash_table->hashes);
    hash_table->hashes = NULL;
    hash_table->entries = NULL;
    hash_table->capacity = 0;
    return 0;
  }
  return 1;
}

static void destroy_hash_table(hash_table_t* hash_table)
{
  TINYOBJ_FREE(hash_table->entries);
  TINYOBJ_FREE(hash_table->hashes);
}

/* Insert with quadratic probing */
static int hash_table_insert_value(unsigned long hash, long value, hash_table_t* hash_table)
{
  /* Insert value */
  unsigned int start_index = hash % hash_table->capacity;
  unsigned int index = start_index;
  hash_table_entry_t* start_entry = hash_table->entries + start_index;
  unsigned int i;
  hash_table_entry_t* entry;

  /*ai: GX-I175 — linear probing visits every slot, so a free slot is found
   * before the table grows; quadratic probing could cycle forever. */
  for (i = 1; hash_table->entries[index].filled; i++)
  {
    if (i >= hash_table->capacity)
      return HASH_TABLE_ERROR;
    index = (start_index + i) % hash_table->capacity;
  }

  entry = hash_table->entries + index;
  entry->hash = hash;
  entry->filled = 1;
  entry->value = value;

  if (index != start_index) {
    /* This is a new entry, but not the start entry, hence we need to add a next pointer to our entry */
    entry->next = start_entry->next;
    start_entry->next = entry;
  }

  return HASH_TABLE_SUCCESS;
}

static int hash_table_insert(unsigned long hash, long value, hash_table_t* hash_table)
{
  int ret = hash_table_insert_value(hash, value, hash_table);
  if (ret == HASH_TABLE_SUCCESS)
  {
    hash_table->hashes[hash_table->n] = hash;
    hash_table->n++;
  }
  return ret;
}

static hash_table_entry_t* hash_table_find(unsigned long hash, hash_table_t* hash_table)
{
  hash_table_entry_t* entry;
  if (!hash_table || !hash_table->entries || hash_table->capacity == 0)
    return NULL;
  entry = hash_table->entries + (hash % hash_table->capacity);
  while (entry)
  {
    if (entry->hash == hash && entry->filled)
    {
      return entry;
    }
    entry = entry->next;
  }
  return NULL;
}

static int hash_table_maybe_grow(unsigned int new_n, hash_table_t* hash_table)
{
  unsigned int new_capacity;
  hash_table_t new_hash_table;
  unsigned int i;

  if (new_n <= hash_table->capacity) {
    return 1;
  }
  if (hash_table->capacity > 0x3FFFFFFFu || new_n > 0x3FFFFFFFu)
    return 0;
  new_capacity = 2 * ((2 * hash_table->capacity) > new_n ? hash_table->capacity : new_n);
  if (new_capacity < hash_table->capacity
      || (size_t)new_capacity > ((size_t)-1)/sizeof(unsigned long)
      || (size_t)new_capacity > ((size_t)-1)/sizeof(hash_table_entry_t))
    return 0;
  /* Build a replacement table transactionally; never orphan the old arrays. */
  new_hash_table.hashes = (unsigned long*)TINYOBJ_MALLOC(
      sizeof(unsigned long) * new_capacity);
  new_hash_table.entries = (hash_table_entry_t*)TINYOBJ_CALLOC(
      new_capacity, sizeof(hash_table_entry_t));
  new_hash_table.capacity = new_capacity;
  new_hash_table.n = hash_table->n;
  if (!new_hash_table.hashes || !new_hash_table.entries) {
    TINYOBJ_FREE(new_hash_table.entries);
    TINYOBJ_FREE(new_hash_table.hashes);
    return 0;
  }
  memcpy(new_hash_table.hashes, hash_table->hashes,
      sizeof(unsigned long) * hash_table->n);

  /* Rehash */
  for (i = 0; i < hash_table->n; i++)
  {
    hash_table_entry_t* entry = hash_table_find(hash_table->hashes[i], hash_table);
    if (!entry || hash_table_insert_value(hash_table->hashes[i],
            entry->value, &new_hash_table) != HASH_TABLE_SUCCESS) {
      TINYOBJ_FREE(new_hash_table.entries);
      TINYOBJ_FREE(new_hash_table.hashes);
      return 0;
    }
  }

  TINYOBJ_FREE(hash_table->entries);
  TINYOBJ_FREE(hash_table->hashes);
  (*hash_table) = new_hash_table;
  return 1;
}

static int hash_table_exists(const char* name, hash_table_t* hash_table)
{
  return hash_table_find(hash_djb2((const unsigned char*)name), hash_table) != NULL;
}

static int hash_table_set(const char* name, unsigned int val, hash_table_t* hash_table)
{
  /* Hash name */
  unsigned long hash;
  hash_table_entry_t* entry;

  if (!name || !hash_table || !hash_table->hashes || !hash_table->entries
      || hash_table->capacity == 0)
    return 0;
  hash = hash_djb2((const unsigned char *)name);
  entry = hash_table_find(hash, hash_table);
  if (entry)
  {
    entry->value = (long)val;
    return 1;
  }

  /* Expand if necessary
   * Grow until the element has been added
   */
  do
  {
    if (!hash_table_maybe_grow(hash_table->n + 1, hash_table))
      return 0;
  }
  while (hash_table_insert(hash, (long)val, hash_table) != HASH_TABLE_SUCCESS);
  return 1;
}

static long hash_table_get(const char* name, hash_table_t* hash_table)
{
  hash_table_entry_t* ret = hash_table_find(hash_djb2((const unsigned char*)(name)), hash_table);
  return ret->value;
}

static void tinyobj_material_free_fields(tinyobj_material_t *material) {
  if (!material) return;
  if (material->name) TINYOBJ_FREE(material->name);
  if (material->ambient_texname) TINYOBJ_FREE(material->ambient_texname);
  if (material->diffuse_texname) TINYOBJ_FREE(material->diffuse_texname);
  if (material->specular_texname) TINYOBJ_FREE(material->specular_texname);
  if (material->specular_highlight_texname)
    TINYOBJ_FREE(material->specular_highlight_texname);
  if (material->bump_texname) TINYOBJ_FREE(material->bump_texname);
  if (material->displacement_texname)
    TINYOBJ_FREE(material->displacement_texname);
  if (material->alpha_texname) TINYOBJ_FREE(material->alpha_texname);
  material->name = NULL;
  material->ambient_texname = NULL;
  material->diffuse_texname = NULL;
  material->specular_texname = NULL;
  material->specular_highlight_texname = NULL;
  material->bump_texname = NULL;
  material->displacement_texname = NULL;
  material->alpha_texname = NULL;
}

static int tinyobj_mtl_dup_field(char **field, const char *value,
                                 unsigned int max_length) {
  char *copy = my_strdup(value, max_length);
  if (!copy) return 0;
  if (*field) TINYOBJ_FREE(*field);
  *field = copy;
  return 1;
}

static tinyobj_material_t *tinyobj_material_add(tinyobj_material_t *prev,
                                                unsigned int num_materials,
                                                tinyobj_material_t *new_mat) {
  tinyobj_material_t *dst;
  size_t count;
  if (num_materials == (unsigned int)-1) return NULL;
  count = (size_t)num_materials + 1;
  if (count > ((size_t)-1) / sizeof(tinyobj_material_t)) return NULL;
  dst = (tinyobj_material_t *)TINYOBJ_REALLOC(
                                      prev, sizeof(tinyobj_material_t) * count);
  if (!dst) return NULL;
  dst[num_materials] = (*new_mat); /* Just copy pointer for char* members */
  return dst;
}

static int tinyobj_parse_and_index_mtl_file(tinyobj_material_t **materials_out,
                                            unsigned int *num_materials_out,
                                            const char *filename,
                                            hash_table_t* material_table) {
  tinyobj_material_t material;
  unsigned int buffer_size = 128;
  char *linebuf;
  FILE *fp;
  unsigned int num_materials = 0;
  tinyobj_material_t *materials = NULL;
  int has_previous_material = 0;
  const char *line_end = NULL;

  if (materials_out == NULL) {
    return TINYOBJ_ERROR_INVALID_PARAMETER;
  }

  if (num_materials_out == NULL) {
    return TINYOBJ_ERROR_INVALID_PARAMETER;
  }

  (*materials_out) = NULL;
  (*num_materials_out) = 0;

  fp = fopen(filename, "rt");
  if (!fp) {
    fprintf(stderr, "TINYOBJ: Error reading file '%s': %s (%d)\n", filename, strerror(errno), errno);
    return TINYOBJ_ERROR_FILE_OPERATION;
  }

  /* Create a default material */
  initMaterial(&material);

  linebuf = (char*)TINYOBJ_MALLOC(buffer_size);
  if (!linebuf) {
    fclose(fp);
    return TINYOBJ_ERROR_OUT_OF_MEMORY;
  }
  while (NULL != dynamic_fgets(&linebuf, &buffer_size, fp)) {
    const char *token = linebuf;

    line_end = token + strlen(token);

    /* Skip leading space. */
    token += strspn(token, " \t");

    assert(token);
    if (token[0] == '\0') continue; /* empty line */

    if (token[0] == '#') continue; /* comment line */

    /* new mtl */
    if ((0 == strncmp(token, "newmtl", 6)) && IS_SPACE((token[6]))) {
      /* flush previous material. */
      if (has_previous_material) {
        tinyobj_material_t *grown = tinyobj_material_add(
            materials, num_materials, &material);
        if (!grown) goto mtl_oom;
        materials = grown;
        num_materials++;
      } else {
        /*ai: GX-I175 — preamble fields before the first newmtl are dropped. */
        tinyobj_material_free_fields(&material);
        has_previous_material = 1;
      }

      /* initial temporary material */
      initMaterial(&material);

      /* set new mtl name, bounded by the current line */
      token += 7;
      skip_space(&token);
      if (!tinyobj_mtl_dup_field(&material.name, token,
              (unsigned int) until_space(token))) goto mtl_oom;

      /* Add material to material table */
      if (material_table
          && !hash_table_set(material.name, num_materials, material_table))
        goto mtl_oom;

      continue;
    }

    /* ambient */
    if (token[0] == 'K' && token[1] == 'a' && IS_SPACE((token[2]))) {
      float r, g, b;
      token += 2;
      parseFloat3(&r, &g, &b, &token);
      material.ambient[0] = r;
      material.ambient[1] = g;
      material.ambient[2] = b;
      continue;
    }

    /* diffuse */
    if (token[0] == 'K' && token[1] == 'd' && IS_SPACE((token[2]))) {
      float r, g, b;
      token += 2;
      parseFloat3(&r, &g, &b, &token);
      material.diffuse[0] = r;
      material.diffuse[1] = g;
      material.diffuse[2] = b;
      continue;
    }

    /* specular */
    if (token[0] == 'K' && token[1] == 's' && IS_SPACE((token[2]))) {
      float r, g, b;
      token += 2;
      parseFloat3(&r, &g, &b, &token);
      material.specular[0] = r;
      material.specular[1] = g;
      material.specular[2] = b;
      continue;
    }

    /* transmittance */
    if (token[0] == 'K' && token[1] == 't' && IS_SPACE((token[2]))) {
      float r, g, b;
      token += 2;
      parseFloat3(&r, &g, &b, &token);
      material.transmittance[0] = r;
      material.transmittance[1] = g;
      material.transmittance[2] = b;
      continue;
    }

    /* ior(index of refraction) */
    if (token[0] == 'N' && token[1] == 'i' && IS_SPACE((token[2]))) {
      token += 2;
      material.ior = parseFloat(&token);
      continue;
    }

    /* emission */
    if (token[0] == 'K' && token[1] == 'e' && IS_SPACE(token[2])) {
      float r, g, b;
      token += 2;
      parseFloat3(&r, &g, &b, &token);
      material.emission[0] = r;
      material.emission[1] = g;
      material.emission[2] = b;
      continue;
    }

    /* shininess */
    if (token[0] == 'N' && token[1] == 's' && IS_SPACE(token[2])) {
      token += 2;
      material.shininess = parseFloat(&token);
      continue;
    }

    /* illum model */
    if (0 == strncmp(token, "illum", 5) && IS_SPACE(token[5])) {
      token += 6;
      material.illum = parseInt(&token);
      continue;
    }

    /* dissolve */
    if ((token[0] == 'd' && IS_SPACE(token[1]))) {
      token += 1;
      material.dissolve = parseFloat(&token);
      continue;
    }
    if (token[0] == 'T' && token[1] == 'r' && IS_SPACE(token[2])) {
      token += 2;
      /* Invert value of Tr(assume Tr is in range [0, 1]) */
      material.dissolve = 1.0f - parseFloat(&token);
      continue;
    }

    /* ambient texture */
    if ((0 == strncmp(token, "map_Ka", 6)) && IS_SPACE(token[6])) {
      token += 7;
      if (!tinyobj_mtl_dup_field(&material.ambient_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* diffuse texture */
    if ((0 == strncmp(token, "map_Kd", 6)) && IS_SPACE(token[6])) {
      token += 7;
      if (!tinyobj_mtl_dup_field(&material.diffuse_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* specular texture */
    if ((0 == strncmp(token, "map_Ks", 6)) && IS_SPACE(token[6])) {
      token += 7;
      if (!tinyobj_mtl_dup_field(&material.specular_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* specular highlight texture */
    if ((0 == strncmp(token, "map_Ns", 6)) && IS_SPACE(token[6])) {
      token += 7;
      if (!tinyobj_mtl_dup_field(&material.specular_highlight_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* bump texture */
    if ((0 == strncmp(token, "map_bump", 8)) && IS_SPACE(token[8])) {
      token += 9;
      if (!tinyobj_mtl_dup_field(&material.bump_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* alpha texture */
    if ((0 == strncmp(token, "map_d", 5)) && IS_SPACE(token[5])) {
      token += 6;
      if (!tinyobj_mtl_dup_field(&material.alpha_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* bump texture */
    if ((0 == strncmp(token, "bump", 4)) && IS_SPACE(token[4])) {
      token += 5;
      if (!tinyobj_mtl_dup_field(&material.bump_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* displacement texture */
    if ((0 == strncmp(token, "disp", 4)) && IS_SPACE(token[4])) {
      token += 5;
      if (!tinyobj_mtl_dup_field(&material.displacement_texname, token,
              (unsigned int) (line_end - token))) goto mtl_oom;
      continue;
    }

    /* @todo { unknown parameter } */
  }

  if (!linebuf) goto mtl_oom;

  if (material.name) {
    /* Flush last material element */
    tinyobj_material_t *grown = tinyobj_material_add(
        materials, num_materials, &material);
    if (!grown) goto mtl_oom;
    materials = grown;
    num_materials++;
  } else {
    /*ai: GX-I175 — no newmtl: release preamble map names before success. */
    tinyobj_material_free_fields(&material);
  }

  fclose(fp);
  (*num_materials_out) = num_materials;
  (*materials_out) = materials;

  TINYOBJ_FREE(linebuf);
  return TINYOBJ_SUCCESS;

mtl_oom:
  tinyobj_material_free_fields(&material);
  tinyobj_materials_free(materials, num_materials);
  if (linebuf) TINYOBJ_FREE(linebuf);
  fclose(fp);
  (*materials_out) = NULL;
  (*num_materials_out) = 0;
  return TINYOBJ_ERROR_OUT_OF_MEMORY;
}

int tinyobj_parse_mtl_file(tinyobj_material_t **materials_out,
                           unsigned int *num_materials_out,
                           const char *filename) {
  return tinyobj_parse_and_index_mtl_file(materials_out, num_materials_out, filename, NULL);
} 


typedef enum {
  COMMAND_EMPTY,
  COMMAND_V,
  COMMAND_VN,
  COMMAND_VT,
  COMMAND_F,
  COMMAND_G,
  COMMAND_O,
  COMMAND_USEMTL,
  COMMAND_MTLLIB,
  COMMAND_ERROR

} CommandType;

typedef struct {
  float vx, vy, vz;
  float nx, ny, nz;
  float tx, ty;

  /* @todo { Use dynamic array } */
  tinyobj_vertex_index_t f[TINYOBJ_MAX_FACES_PER_F_LINE];
  unsigned int num_f;
  //ai: GX-I175 — raw source corner count when triangulation is deferred.
  unsigned int num_f_raw;

  int f_num_verts[TINYOBJ_MAX_FACES_PER_F_LINE];
  unsigned int num_f_num_verts;

  //ai: GX-I175 — heap fallback only when the inline face slots overflow.
  /* oversized faces use these heap arrays; NULL means inline. */
  tinyobj_vertex_index_t *f_alloc;
  int *f_num_verts_alloc;

  const char *group_name;
  unsigned int group_name_len;
  int pad0;

  const char *object_name;
  unsigned int object_name_len;
  int pad1;

  const char *material_name;
  unsigned int material_name_len;
  int pad2;

  const char *mtllib_name;
  unsigned int mtllib_name_len;

  CommandType type;
  int error_code;
} Command;

static int parseLine(Command *command, const char *p, unsigned int p_len,
                     int triangulate) {
  char linebuf[4096];
  const char *token;
  //ai: GX-I175 — reject overlong non-comment records before the fixed copy.
  //    A skipped v/vt/vn or o/usemtl declaration would shift later indices,
  //    so only comments and blank records are safe to ignore at this length.
  if (p_len >= sizeof(linebuf)) {
    unsigned int start = 0;
    command->f_alloc = NULL;
    command->f_num_verts_alloc = NULL;
    command->num_f_raw = 0;
    command->error_code = 0;
    while (start < p_len && IS_SPACE(p[start])) start++;
    if (start >= p_len || p[start] == '#' || p[start] == '\r'
        || p[start] == '\n' || p[start] == '\0') {
      command->type = COMMAND_EMPTY;
      return 0;
    }
    command->type = COMMAND_ERROR;
    command->error_code = TINYOBJ_ERROR_INVALID_PARAMETER;
    return 0;
  }

  memcpy(linebuf, p, p_len);
  linebuf[p_len] = '\0';

  token = linebuf;

  command->type = COMMAND_EMPTY;
  command->f_alloc = NULL;
  command->f_num_verts_alloc = NULL;
  command->num_f_raw = 0;
  command->error_code = 0;

  /* Skip leading space. */
  skip_space(&token);

  assert(token);
  if (token[0] == '\0') { /* empty line */
    return 0;
  }

  if (token[0] == '#') { /* comment line */
    return 0;
  }

  /* vertex */
  if (token[0] == 'v' && IS_SPACE((token[1]))) {
    float x, y, z;
    token += 2;
    parseFloat3(&x, &y, &z, &token);
    command->vx = x;
    command->vy = y;
    command->vz = z;
    command->type = COMMAND_V;
    return 1;
  }

  /* normal */
  if (token[0] == 'v' && token[1] == 'n' && IS_SPACE((token[2]))) {
    float x, y, z;
    token += 3;
    parseFloat3(&x, &y, &z, &token);
    command->nx = x;
    command->ny = y;
    command->nz = z;
    command->type = COMMAND_VN;
    return 1;
  }

  /* texcoord */
  if (token[0] == 'v' && token[1] == 't' && IS_SPACE((token[2]))) {
    float x, y;
    token += 3;
    parseFloat2(&x, &y, &token);
    command->tx = x;
    command->ty = y;
    command->type = COMMAND_VT;
    return 1;
  }

  /* face */
  if (token[0] == 'f' && IS_SPACE((token[1]))) {
    unsigned int num_f = 0;
    unsigned int capacity = TINYOBJ_MAX_FACES_PER_F_LINE;
    tinyobj_vertex_index_t local_f[TINYOBJ_MAX_FACES_PER_F_LINE];
    tinyobj_vertex_index_t *f = local_f;

    token += 2;
    skip_space(&token);

    while (!IS_NEW_LINE(token[0])) {
      tinyobj_vertex_index_t vi = parseRawTriple(&token);
      skip_space_and_cr(&token);

      if (num_f == capacity) {
        unsigned int next_capacity = capacity * 2;
        tinyobj_vertex_index_t *grown = (tinyobj_vertex_index_t *)TINYOBJ_MALLOC(
            sizeof(tinyobj_vertex_index_t) * next_capacity);
        if (!grown) {
          if (f != local_f) TINYOBJ_FREE(f);
          command->type = COMMAND_ERROR;
          command->error_code = TINYOBJ_ERROR_OUT_OF_MEMORY;
          return 0;
        }
        memcpy(grown, f, sizeof(tinyobj_vertex_index_t) * num_f);
        if (f != local_f) TINYOBJ_FREE(f);
        f = grown;
        capacity = next_capacity;
      }

      f[num_f] = vi;
      num_f++;
    }

    if (num_f < 3) {
      if (f != local_f) TINYOBJ_FREE(f);
      command->type = COMMAND_EMPTY;
      return 0;
    }

    command->type = COMMAND_F;

    if (triangulate) {
      //ai: GX-I175 — keep the raw ring; the attribute pass triangulates with
      //    positions so concave faces are not forced through a fan.
      unsigned int triangle_count = num_f - 2;
      unsigned int corner_count = 3 * triangle_count;
      command->num_f_raw = num_f;
      if (num_f > TINYOBJ_MAX_FACES_PER_F_LINE) {
        command->f_alloc = f;
        f = local_f; /* ownership moved to the command */
      } else {
        unsigned int k;
        for (k = 0; k < num_f; k++) command->f[k] = f[k];
      }
      command->num_f = corner_count;
      command->num_f_num_verts = triangle_count;
    } else {
      unsigned int k;
      if (num_f > TINYOBJ_MAX_FACES_PER_F_LINE) {
        command->f_alloc = (tinyobj_vertex_index_t *)TINYOBJ_MALLOC(
            sizeof(tinyobj_vertex_index_t) * num_f);
        command->f_num_verts_alloc = (int *)TINYOBJ_MALLOC(sizeof(int));
        if (!command->f_alloc || !command->f_num_verts_alloc) {
          if (command->f_alloc) TINYOBJ_FREE(command->f_alloc);
          if (command->f_num_verts_alloc) TINYOBJ_FREE(command->f_num_verts_alloc);
          command->f_alloc = NULL;
          command->f_num_verts_alloc = NULL;
          if (f != local_f) TINYOBJ_FREE(f);
          command->type = COMMAND_ERROR;
          command->error_code = TINYOBJ_ERROR_OUT_OF_MEMORY;
          return 0;
        }
        for (k = 0; k < num_f; k++) command->f_alloc[k] = f[k];
        command->f_num_verts_alloc[0] = (int)num_f;
      } else {
        for (k = 0; k < num_f; k++) command->f[k] = f[k];
        command->f_num_verts[0] = (int)num_f;
      }

      command->num_f = num_f;
      command->num_f_num_verts = 1;
      command->num_f_raw = num_f;
    }

    if (f != local_f) TINYOBJ_FREE(f);
    return 1;
  }

  /* use mtl */
  if ((0 == strncmp(token, "usemtl", 6)) && IS_SPACE((token[6]))) {
    token += 7;

    skip_space(&token);
    command->material_name = p + (token - linebuf);
    command->material_name_len = (unsigned int)length_until_newline(
                                                                    token, (p_len - (unsigned int)(token - linebuf)) + 1);
    command->type = COMMAND_USEMTL;

    return 1;
  }

  /* load mtl */
  if ((0 == strncmp(token, "mtllib", 6)) && IS_SPACE((token[6]))) {
    /* By specification, `mtllib` should be appear only once in .obj */
    token += 7;

    skip_space(&token);
    command->mtllib_name = p + (token - linebuf);
    command->mtllib_name_len = (unsigned int)length_until_newline(
                                                                  token, p_len - (unsigned int)(token - linebuf)) +
      1;
    command->type = COMMAND_MTLLIB;

    return 1;
  }

  /* group name */
  if (token[0] == 'g' && IS_SPACE((token[1]))) {
    /* @todo { multiple group name. } */
    token += 2;

    command->group_name = p + (token - linebuf);
    command->group_name_len = (unsigned int)length_until_newline(
                                                                 token, p_len - (unsigned int)(token - linebuf)) +
      1;
    command->type = COMMAND_G;

    return 1;
  }

  /* object name */
  if (token[0] == 'o' && IS_SPACE((token[1]))) {
    /* @todo { multiple object name? } */
    token += 2;

    command->object_name = p + (token - linebuf);
    command->object_name_len = (unsigned int)length_until_newline(
                                                                  token, p_len - (unsigned int)(token - linebuf)) +
      1;
    command->type = COMMAND_O;

    return 1;
  }

  return 0;
}

//ai: GX-I175 — preserve the legacy fan as the fallback for convex/degenerate
//    rings; concave rings are ear-clipped against projected positions.
static void tinyobj_fan_face(const tinyobj_vertex_index_t *ring,
                             unsigned int count,
                             tinyobj_vertex_index_t *out) {
  unsigned int k;
  for (k = 2; k < count; k++) {
    out[3 * (k - 2) + 0] = ring[0];
    out[3 * (k - 2) + 1] = ring[k - 1];
    out[3 * (k - 2) + 2] = ring[k];
  }
}

static int tinyobj_point_in_tri(double ax, double ay, double bx, double by,
                                double cx, double cy, double px, double py,
                                double orient) {
  double e = 1.0e-9;
  double c1 = (bx - ax) * (py - ay) - (by - ay) * (px - ax);
  double c2 = (cx - bx) * (py - by) - (cy - by) * (px - bx);
  double c3 = (ax - cx) * (py - cy) - (ay - cy) * (px - cx);
  return c1 * orient >= -e && c2 * orient >= -e && c3 * orient >= -e;
}

static int tinyobj_earclip_face(const float *vertices,
                                unsigned int vertexCount,
                                const tinyobj_vertex_index_t *ring,
                                unsigned int count,
                                tinyobj_vertex_index_t *out) {
  unsigned int stack_idx[64];
  double stack_x[64], stack_y[64];
  unsigned int *idx = stack_idx;
  double *xs = stack_x, *ys = stack_y;
  int heap = 0;
  unsigned int i;
  double nx = 0.0, ny = 0.0, nz = 0.0, area2 = 0.0, orient;
  double anx, any, anz;
  int au = 0, av = 1;
  int convex = 1;
  unsigned int remaining, tri = 0;

  if (count < 4) return 0;
  /*ai: GX-I175 — never sample positions for an unresolved face index. */
  for (i = 0; i < count; i++) {
    if (ring[i].v_idx < 0 || (unsigned int)ring[i].v_idx >= vertexCount)
      return 0;
  }
  for (i = 0; i < count; i++) {
    unsigned int j = (i + 1) % count;
    const float *p = &vertices[ring[i].v_idx * 3];
    const float *q = &vertices[ring[j].v_idx * 3];
    nx += ((double)p[1] - (double)q[1]) * ((double)p[2] + (double)q[2]);
    ny += ((double)p[2] - (double)q[2]) * ((double)p[0] + (double)q[0]);
    nz += ((double)p[0] - (double)q[0]) * ((double)p[1] + (double)q[1]);
  }
  anx = nx < 0.0 ? -nx : nx;
  any = ny < 0.0 ? -ny : ny;
  anz = nz < 0.0 ? -nz : nz;
  if (anx >= any && anx >= anz) { au = 1; av = 2; }
  else if (any >= anx && any >= anz) { au = 0; av = 2; }
  if (count > 64) {
    idx = (unsigned int *)TINYOBJ_MALLOC(sizeof(unsigned int) * count);
    xs = (double *)TINYOBJ_MALLOC(sizeof(double) * count);
    ys = (double *)TINYOBJ_MALLOC(sizeof(double) * count);
    if (!idx || !xs || !ys) {
      TINYOBJ_FREE(idx);
      TINYOBJ_FREE(xs);
      TINYOBJ_FREE(ys);
      return 0;
    }
    heap = 1;
  }
  for (i = 0; i < count; i++) {
    const float *p = &vertices[ring[i].v_idx * 3];
    xs[i] = (double)p[au];
    ys[i] = (double)p[av];
  }
  for (i = 0; i < count; i++) {
    unsigned int j = (i + 1) % count;
    area2 += xs[i] * ys[j] - xs[j] * ys[i];
  }
  if (area2 > -1.0e-12 && area2 < 1.0e-12) {
    if (heap) {
      TINYOBJ_FREE(idx);
      TINYOBJ_FREE(xs);
      TINYOBJ_FREE(ys);
    }
    return 0;
  }
  orient = area2 > 0.0 ? 1.0 : -1.0;
  for (i = 0; i < count; i++) {
    unsigned int prev = (i + count - 1) % count;
    unsigned int next = (i + 1) % count;
    double cross = (xs[i] - xs[prev]) * (ys[next] - ys[i])
        - (ys[i] - ys[prev]) * (xs[next] - xs[i]);
    if (cross * orient <= 1.0e-9) {
      convex = 0;
      break;
    }
  }
  if (convex) {
    if (heap) {
      TINYOBJ_FREE(idx);
      TINYOBJ_FREE(xs);
      TINYOBJ_FREE(ys);
    }
    return 0;
  }
  for (i = 0; i < count; i++) idx[i] = i;
  remaining = count;
  while (remaining > 3) {
    int found = 0;
    unsigned int pos;
    for (pos = 0; pos < remaining; pos++) {
      unsigned int prev = idx[(pos + remaining - 1) % remaining];
      unsigned int curr = idx[pos];
      unsigned int next = idx[(pos + 1) % remaining];
      double cross = (xs[curr] - xs[prev]) * (ys[next] - ys[curr])
          - (ys[curr] - ys[prev]) * (xs[next] - xs[curr]);
      int inside = 0;
      unsigned int t;
      if (cross * orient <= 1.0e-9) continue;
      for (t = 0; t < remaining; t++) {
        unsigned int q = idx[t];
        if (q == prev || q == curr || q == next) continue;
        if (tinyobj_point_in_tri(xs[prev], ys[prev], xs[curr], ys[curr],
                xs[next], ys[next], xs[q], ys[q], orient)) {
          inside = 1;
          break;
        }
      }
      if (inside) continue;
      out[3 * tri + 0] = ring[prev];
      out[3 * tri + 1] = ring[curr];
      out[3 * tri + 2] = ring[next];
      tri++;
      for (t = pos; t + 1 < remaining; t++) idx[t] = idx[t + 1];
      remaining--;
      found = 1;
      break;
    }
    if (!found) {
      if (heap) {
        TINYOBJ_FREE(idx);
        TINYOBJ_FREE(xs);
        TINYOBJ_FREE(ys);
      }
      return 0;
    }
  }
  out[3 * tri + 0] = ring[idx[0]];
  out[3 * tri + 1] = ring[idx[1]];
  out[3 * tri + 2] = ring[idx[2]];
  tri++;
  if (heap) {
    TINYOBJ_FREE(idx);
    TINYOBJ_FREE(xs);
    TINYOBJ_FREE(ys);
  }
  return tri == count - 2;
}

typedef struct {
  unsigned int pos;
  unsigned int len;
} LineInfo;

static int is_line_ending(const char *p, unsigned int i, unsigned int end_i) {
  if (p[i] == '\0') return 1;
  if (p[i] == '\n') return 1; /* this includes \r\n */
  if (p[i] == '\r') {
    if (((i + 1) < end_i) && (p[i + 1] != '\n')) { /* detect only \r case */
      return 1;
    }
  }
  return 0;
}

int tinyobj_parse_obj(tinyobj_attrib_t *attrib, tinyobj_shape_t **shapes,
                      unsigned int *num_shapes, tinyobj_material_t **materials_out,
                      unsigned int *num_materials_out, const char *buf, unsigned int len,
                      unsigned int flags) {
  LineInfo *line_infos = NULL;
  Command *commands = NULL;
  unsigned int num_lines = 0;

  unsigned int num_v = 0;
  unsigned int num_vn = 0;
  unsigned int num_vt = 0;
  unsigned int num_f = 0;
  unsigned int num_faces = 0;

  int mtllib_line_index = -1;

  tinyobj_material_t *materials = NULL;
  unsigned int num_materials = 0;

  hash_table_t material_table;

  if (len < 1) return TINYOBJ_ERROR_INVALID_PARAMETER;
  if (attrib == NULL) return TINYOBJ_ERROR_INVALID_PARAMETER;
  if (shapes == NULL) return TINYOBJ_ERROR_INVALID_PARAMETER;
  if (num_shapes == NULL) return TINYOBJ_ERROR_INVALID_PARAMETER;
  if (buf == NULL) return TINYOBJ_ERROR_INVALID_PARAMETER;
  if (materials_out == NULL) return TINYOBJ_ERROR_INVALID_PARAMETER;
  if (num_materials_out == NULL) return TINYOBJ_ERROR_INVALID_PARAMETER;

  tinyobj_attrib_init(attrib);
  *shapes = NULL;
  *num_shapes = 0;
  *materials_out = NULL;
  *num_materials_out = 0;
   /* 1. Find '\n' and create line data. */
  {
    unsigned int i;
    unsigned int end_idx = len;
    unsigned int prev_pos = 0;
    unsigned int line_no = 0;
    unsigned int last_line_ending = 0;

    /* Count # of lines. */
    for (i = 0; i < end_idx; i++) {
      if (is_line_ending(buf, i, end_idx)) {
        num_lines++;
        last_line_ending = i;
      }
    }
    /* The last char from the input may not be a line
     * ending character so add an extra line if there
     * are more characters after the last line ending
     * that was found. */
    if (end_idx - last_line_ending > 0) {
        num_lines++;
    }

    if (num_lines == 0) return TINYOBJ_ERROR_EMPTY;
    if ((size_t)num_lines > ((size_t)-1)/sizeof(LineInfo))
      return TINYOBJ_ERROR_OUT_OF_MEMORY;

    line_infos = (LineInfo *)TINYOBJ_MALLOC(sizeof(LineInfo) * num_lines);
    if (!line_infos) return TINYOBJ_ERROR_OUT_OF_MEMORY;

    /* Fill line infos. */
    for (i = 0; i < end_idx; i++) {
      if (is_line_ending(buf, i, end_idx)) {
        line_infos[line_no].pos = prev_pos;
        line_infos[line_no].len = i - prev_pos;
         
// ---- QUICK BUG FIX : https://github.com/raysan5/raylib/issues/3473
        if ( i > 0 && buf[i-1] == '\r' ) line_infos[line_no].len--;
// --------

        prev_pos = i + 1;
        line_no++;
      }
    }
    if (end_idx - last_line_ending > 0) {
      line_infos[line_no].pos = prev_pos;
      line_infos[line_no].len = end_idx - 1 - last_line_ending;
    }
  }

  if ((size_t)num_lines > ((size_t)-1)/sizeof(Command)) {
    TINYOBJ_FREE(line_infos);
    return TINYOBJ_ERROR_OUT_OF_MEMORY;
  }
  commands = (Command *)TINYOBJ_MALLOC(sizeof(Command) * num_lines);
  if (!commands) {
    TINYOBJ_FREE(line_infos);
    return TINYOBJ_ERROR_OUT_OF_MEMORY;
  }
  //ai: GX-I175 — zero the command array so a fatal prefix can be unwound.
  memset(commands, 0, sizeof(Command) * num_lines);

  {
    //ai: GX-I175 — test hook forces hash growth on a small MTL fixture.
    unsigned int hash_capacity = HASH_TABLE_DEFAULT_SIZE;
    const char *hashHook = getenv("GX_T_MTL_HASH_CAPACITY");
    if (hashHook && hashHook[0]) {
      int hookValue = atoi(hashHook);
      if (hookValue >= 1 && hookValue <= 65536)
        hash_capacity = (unsigned int)hookValue;
    }
    if (!create_hash_table(hash_capacity, &material_table)) {
      TINYOBJ_FREE(commands);
      TINYOBJ_FREE(line_infos);
      return TINYOBJ_ERROR_OUT_OF_MEMORY;
    }
  }

  /* 2. parse each line */
  {
    unsigned int i = 0;
    int parse_error = 0;
    for (i = 0; i < num_lines; i++) {
      int ret = parseLine(&commands[i], &buf[line_infos[i].pos],
                          line_infos[i].len, flags & TINYOBJ_FLAG_TRIANGULATE);
      if (commands[i].type == COMMAND_ERROR) {
        parse_error = commands[i].error_code;
        break;
      }
      if (ret) {
        if (commands[i].type == COMMAND_V) {
          if (num_v == UINT_MAX) { parse_error = TINYOBJ_ERROR_OUT_OF_MEMORY; break; }
          num_v++;
        } else if (commands[i].type == COMMAND_VN) {
          if (num_vn == UINT_MAX) { parse_error = TINYOBJ_ERROR_OUT_OF_MEMORY; break; }
          num_vn++;
        } else if (commands[i].type == COMMAND_VT) {
          if (num_vt == UINT_MAX) { parse_error = TINYOBJ_ERROR_OUT_OF_MEMORY; break; }
          num_vt++;
        } else if (commands[i].type == COMMAND_F) {
          if (commands[i].num_f > UINT_MAX - num_f
              || commands[i].num_f_num_verts > UINT_MAX - num_faces) {
            parse_error = TINYOBJ_ERROR_OUT_OF_MEMORY;
            break;
          }
          num_f += commands[i].num_f;
          num_faces += commands[i].num_f_num_verts;
        }

        if (commands[i].type == COMMAND_MTLLIB) {
          mtllib_line_index = (int)i;
        }
      }
    }

    if (parse_error) {
      //ai: GX-I175 — allocation/overlong failure must not publish a partial
      //    parse that silently shifts later indices.
      unsigned int cleanup_i;
      for (cleanup_i = 0; cleanup_i < num_lines; cleanup_i++) {
        if (commands[cleanup_i].f_alloc)
          TINYOBJ_FREE(commands[cleanup_i].f_alloc);
        if (commands[cleanup_i].f_num_verts_alloc)
          TINYOBJ_FREE(commands[cleanup_i].f_num_verts_alloc);
      }
      TINYOBJ_FREE(commands);
      TINYOBJ_FREE(line_infos);
      destroy_hash_table(&material_table);
      tinyobj_attrib_free(attrib);
      *shapes = NULL;
      *num_shapes = 0;
      *materials_out = NULL;
      *num_materials_out = 0;
      return parse_error;
    }
  }

  /* line_infos are not used anymore. Release memory. */
  if (line_infos) {
    TINYOBJ_FREE(line_infos);
    line_infos = NULL;
  }

  /* Load material(if exits) */
  if (!(flags & TINYOBJ_FLAG_NO_MTL) && mtllib_line_index >= 0 &&
      commands[mtllib_line_index].mtllib_name &&
      commands[mtllib_line_index].mtllib_name_len > 0) {
    char *filename = my_strndup(commands[mtllib_line_index].mtllib_name,
                                commands[mtllib_line_index].mtllib_name_len);

    if (!filename) goto obj_oom;

    int ret = tinyobj_parse_and_index_mtl_file(&materials, &num_materials, filename, &material_table);

    if (ret == TINYOBJ_ERROR_OUT_OF_MEMORY) {
      TINYOBJ_FREE(filename);
      goto obj_oom;
    }
    if (ret != TINYOBJ_SUCCESS) {
      /* warning. */
      fprintf(stderr, "TINYOBJ: Failed to parse material file '%s': %d\n", filename, ret);
    }

    TINYOBJ_FREE(filename);

  }

  /* Construct attributes */

  {
    unsigned int v_count = 0;
    unsigned int n_count = 0;
    unsigned int t_count = 0;
    unsigned int f_count = 0;
    unsigned int face_count = 0;
    int material_id = -1; /* -1 = default unknown material. */
    int triangulate = (flags & TINYOBJ_FLAG_TRIANGULATE) != 0;
    unsigned int i = 0;

    if ((size_t)num_v > ((size_t)-1)/(3*sizeof(float))
        || (size_t)num_vn > ((size_t)-1)/(3*sizeof(float))
        || (size_t)num_vt > ((size_t)-1)/(2*sizeof(float))
        || (size_t)num_f > ((size_t)-1)/sizeof(tinyobj_vertex_index_t)
        || (size_t)num_faces > ((size_t)-1)/sizeof(int))
      goto obj_oom;
    attrib->vertices = (float *)TINYOBJ_MALLOC(sizeof(float) * num_v * 3);
    attrib->num_vertices = (unsigned int)num_v;
    attrib->normals = (float *)TINYOBJ_MALLOC(sizeof(float) * num_vn * 3);
    attrib->num_normals = (unsigned int)num_vn;
    attrib->texcoords = (float *)TINYOBJ_MALLOC(sizeof(float) * num_vt * 2);
    attrib->num_texcoords = (unsigned int)num_vt;
    attrib->faces = (tinyobj_vertex_index_t *)TINYOBJ_MALLOC(sizeof(tinyobj_vertex_index_t) * num_f);
    attrib->face_num_verts = (int *)TINYOBJ_MALLOC(sizeof(int) * num_faces);
    
    attrib->num_faces = (unsigned int)num_faces;
    attrib->num_face_num_verts = (unsigned int)num_f;
    
    attrib->material_ids = (int *)TINYOBJ_MALLOC(sizeof(int) * num_faces);

    /*ai: GX-I175 — an OOM must not leave a partially filled attribute set. */
    if ((num_v > 0 && !attrib->vertices)
        || (num_vn > 0 && !attrib->normals)
        || (num_vt > 0 && !attrib->texcoords)
        || (num_f > 0 && !attrib->faces)
        || (num_faces > 0 && !attrib->face_num_verts)
        || (num_faces > 0 && !attrib->material_ids))
      goto obj_oom;

    for (i = 0; i < num_lines; i++) {
      if (commands[i].type == COMMAND_EMPTY) {
        continue;
      } else if (commands[i].type == COMMAND_USEMTL) {
        /* @todo
           if (commands[t][i].material_name &&
           commands[t][i].material_name_len > 0) {
           std::string material_name(commands[t][i].material_name,
           commands[t][i].material_name_len);

           if (material_map.find(material_name) != material_map.end()) {
           material_id = material_map[material_name];
           } else {
        // Assign invalid material ID
        material_id = -1;
        }
        }
        */
        if (commands[i].material_name &&
           commands[i].material_name_len >0) 
        {
          /* Create a null terminated string */
          char* material_name_null_term = (char*) TINYOBJ_MALLOC(commands[i].material_name_len + 1);
          if (!material_name_null_term) goto obj_oom;
          memcpy((void*) material_name_null_term, (const void*) commands[i].material_name, commands[i].material_name_len);
          material_name_null_term[commands[i].material_name_len] = 0;

          if (hash_table_exists(material_name_null_term, &material_table))
            material_id = (int)hash_table_get(material_name_null_term, &material_table);
          else
            material_id = -1;

          TINYOBJ_FREE(material_name_null_term);
        }
      } else if (commands[i].type == COMMAND_V) {
        attrib->vertices[3 * v_count + 0] = commands[i].vx;
        attrib->vertices[3 * v_count + 1] = commands[i].vy;
        attrib->vertices[3 * v_count + 2] = commands[i].vz;
        v_count++;
      } else if (commands[i].type == COMMAND_VN) {
        attrib->normals[3 * n_count + 0] = commands[i].nx;
        attrib->normals[3 * n_count + 1] = commands[i].ny;
        attrib->normals[3 * n_count + 2] = commands[i].nz;
        n_count++;
      } else if (commands[i].type == COMMAND_VT) {
        attrib->texcoords[2 * t_count + 0] = commands[i].tx;
        attrib->texcoords[2 * t_count + 1] = commands[i].ty;
        t_count++;
      } else if (commands[i].type == COMMAND_F) {
        unsigned int rawCount = commands[i].num_f_raw;
        tinyobj_vertex_index_t *raw = commands[i].f_alloc
            ? commands[i].f_alloc : commands[i].f;
        unsigned int k = 0;
        for (k = 0; k < rawCount; k++) {
          tinyobj_vertex_index_t vi = raw[k];
          raw[k].v_idx = fixIndex(vi.v_idx, v_count);
          raw[k].vn_idx = fixIndex(vi.vn_idx, n_count);
          raw[k].vt_idx = fixIndex(vi.vt_idx, t_count);
        }
        if (triangulate) {
          unsigned int triCount = commands[i].num_f_num_verts;
          if (rawCount == 3) {
            for (k = 0; k < 3; k++)
              attrib->faces[f_count + k] = raw[k];
          } else if (!tinyobj_earclip_face(attrib->vertices, v_count, raw,
                         rawCount, attrib->faces + f_count)) {
            tinyobj_fan_face(raw, rawCount, attrib->faces + f_count);
          }
          for (k = 0; k < triCount; k++) {
            attrib->material_ids[face_count + k] = material_id;
            attrib->face_num_verts[face_count + k] = 3;
          }
          f_count += 3 * triCount;
          face_count += triCount;
        } else {
          for (k = 0; k < rawCount; k++)
            attrib->faces[f_count + k] = raw[k];
          attrib->material_ids[face_count] = material_id;
          attrib->face_num_verts[face_count] = (int)rawCount;
          f_count += rawCount;
          face_count++;
        }
      }
    }
  }

  /* 5. Construct shape information. */
  {
    unsigned int face_count = 0;
    unsigned int i = 0;
    unsigned int n = 0;
    unsigned int shape_idx = 0;

    const char *shape_name = NULL;
    unsigned int shape_name_len = 0;
    const char *prev_shape_name = NULL;
    unsigned int prev_shape_name_len = 0;
    unsigned int prev_shape_face_offset = 0;
    unsigned int prev_face_offset = 0;
    unsigned int emitted_face_count = 0;
    unsigned int prev_emitted_face_offset = 0;
    unsigned int prev_shape_emitted_face_offset = 0;
    tinyobj_shape_t prev_shape = {NULL, 0, 0};

    /* Find the number of shapes in .obj */
    for (i = 0; i < num_lines; i++) {
      if (commands[i].type == COMMAND_O || commands[i].type == COMMAND_G) {
        n++;
      }
    }

    /* Allocate array of shapes with maximum possible size(+1 for unnamed
     * group/object).
     * Actual # of shapes found in .obj is determined in the later */
    if (n == (unsigned int)-1
        || (size_t)(n + 1) > ((size_t)-1)/sizeof(tinyobj_shape_t))
      goto obj_oom;
    (*shapes) = (tinyobj_shape_t*)TINYOBJ_MALLOC(sizeof(tinyobj_shape_t) * (n + 1));
    if (!(*shapes)) goto obj_oom;

    for (i = 0; i < num_lines; i++) {
      if (commands[i].type == COMMAND_O || commands[i].type == COMMAND_G) {
        if (commands[i].type == COMMAND_O) {
          shape_name = commands[i].object_name;
          shape_name_len = commands[i].object_name_len;
        } else {
          shape_name = commands[i].group_name;
          shape_name_len = commands[i].group_name_len;
        }

        if (face_count == 0) {
          /* 'o' or 'g' appears before any 'f' */
          prev_shape_name = shape_name;
          prev_shape_name_len = shape_name_len;
          prev_shape_face_offset = face_count;
          prev_face_offset = face_count;
          prev_emitted_face_offset = emitted_face_count;
          prev_shape_emitted_face_offset = emitted_face_count;
        } else {
          if (shape_idx == 0) {
            /* 'o' or 'g' after some 'v' lines. */
            (*shapes)[shape_idx].name = my_strndup(
                                                   prev_shape_name, prev_shape_name_len); /* may be NULL */
            (*shapes)[shape_idx].face_offset = prev_shape.face_offset;
            (*shapes)[shape_idx].length = face_count - prev_face_offset;
            (*shapes)[shape_idx].emitted_face_offset =
              prev_shape_emitted_face_offset;
            (*shapes)[shape_idx].emitted_face_length =
              emitted_face_count - prev_shape_emitted_face_offset;
            shape_idx++;

            prev_face_offset = face_count;
            prev_emitted_face_offset = emitted_face_count;

          } else {
            if ((face_count - prev_face_offset) > 0) {
              (*shapes)[shape_idx].name =
                my_strndup(prev_shape_name, prev_shape_name_len);
              (*shapes)[shape_idx].face_offset = prev_face_offset;
              (*shapes)[shape_idx].length = face_count - prev_face_offset;
              (*shapes)[shape_idx].emitted_face_offset =
                prev_emitted_face_offset;
              (*shapes)[shape_idx].emitted_face_length =
                emitted_face_count - prev_emitted_face_offset;
              shape_idx++;
              prev_face_offset = face_count;
              prev_emitted_face_offset = emitted_face_count;
            }
          }

          /* Record shape info for succeeding 'o' or 'g' command. */
          prev_shape_name = shape_name;
          prev_shape_name_len = shape_name_len;
          prev_shape_face_offset = face_count;
          prev_shape_emitted_face_offset = emitted_face_count;
        }
      }
      if (commands[i].type == COMMAND_F) {
        face_count++;
        emitted_face_count += commands[i].num_f_num_verts;
      }
    }

    if ((face_count - prev_face_offset) > 0) {
      unsigned int length = face_count - prev_shape_face_offset;
      if (length > 0) {
        (*shapes)[shape_idx].name =
          my_strndup(prev_shape_name, prev_shape_name_len);
        (*shapes)[shape_idx].face_offset = prev_face_offset;
        (*shapes)[shape_idx].length = face_count - prev_face_offset;
        (*shapes)[shape_idx].emitted_face_offset = prev_emitted_face_offset;
        (*shapes)[shape_idx].emitted_face_length =
          emitted_face_count - prev_emitted_face_offset;
        shape_idx++;
      }
    } else {
      /* Guess no 'v' line occurrence after 'o' or 'g', so discards current
       * shape information. */
    }

    (*num_shapes) = shape_idx;
  }

  if (commands) {
    //ai: GX-I175 — per-face heap storage is owned by the command array.
    unsigned int cleanup_i;
    for (cleanup_i = 0; cleanup_i < num_lines; cleanup_i++) {
      if (commands[cleanup_i].f_alloc) TINYOBJ_FREE(commands[cleanup_i].f_alloc);
      if (commands[cleanup_i].f_num_verts_alloc)
        TINYOBJ_FREE(commands[cleanup_i].f_num_verts_alloc);
    }
    TINYOBJ_FREE(commands);
  }

  destroy_hash_table(&material_table);
  
  (*materials_out) = materials;
  (*num_materials_out) = num_materials;

  return TINYOBJ_SUCCESS;

obj_oom:
  /*ai: GX-I175 — every post-parse allocation failure unwinds the whole build. */
  if (commands) {
    unsigned int cleanup_i;
    for (cleanup_i = 0; cleanup_i < num_lines; cleanup_i++) {
      if (commands[cleanup_i].f_alloc)
        TINYOBJ_FREE(commands[cleanup_i].f_alloc);
      if (commands[cleanup_i].f_num_verts_alloc)
        TINYOBJ_FREE(commands[cleanup_i].f_num_verts_alloc);
    }
    TINYOBJ_FREE(commands);
    commands = NULL;
  }
  if (line_infos) {
    TINYOBJ_FREE(line_infos);
    line_infos = NULL;
  }
  destroy_hash_table(&material_table);
  tinyobj_attrib_free(attrib);
  tinyobj_shapes_free(*shapes, *num_shapes);
  *shapes = NULL;
  *num_shapes = 0;
  tinyobj_materials_free(materials, num_materials);
  *materials_out = NULL;
  *num_materials_out = 0;
  return TINYOBJ_ERROR_OUT_OF_MEMORY;
}

void tinyobj_attrib_init(tinyobj_attrib_t *attrib) {
  attrib->vertices = NULL;
  attrib->num_vertices = 0;
  attrib->normals = NULL;
  attrib->num_normals = 0;
  attrib->texcoords = NULL;
  attrib->num_texcoords = 0;
  attrib->faces = NULL;
  attrib->num_faces = 0;
  attrib->face_num_verts = NULL;
  attrib->num_face_num_verts = 0;
  attrib->material_ids = NULL;
}

void tinyobj_attrib_free(tinyobj_attrib_t *attrib) {
  if (attrib->vertices) TINYOBJ_FREE(attrib->vertices);
  if (attrib->normals) TINYOBJ_FREE(attrib->normals);
  if (attrib->texcoords) TINYOBJ_FREE(attrib->texcoords);
  if (attrib->faces) TINYOBJ_FREE(attrib->faces);
  if (attrib->face_num_verts) TINYOBJ_FREE(attrib->face_num_verts);
  if (attrib->material_ids) TINYOBJ_FREE(attrib->material_ids);
  /*ai: GX-I175 — a failed parse is unwound by both the parser and caller. */
  tinyobj_attrib_init(attrib);
}

void tinyobj_shapes_free(tinyobj_shape_t *shapes, unsigned int num_shapes) {
  unsigned int i;
  if (shapes == NULL) return;

  for (i = 0; i < num_shapes; i++) {
    if (shapes[i].name) TINYOBJ_FREE(shapes[i].name);
  }

  TINYOBJ_FREE(shapes);
}

void tinyobj_materials_free(tinyobj_material_t *materials,
                            unsigned int num_materials) {
  unsigned int i;
  if (materials == NULL) return;

  for (i = 0; i < num_materials; i++) {
    tinyobj_material_free_fields(&materials[i]);
  }

  TINYOBJ_FREE(materials);
}
#endif /* TINYOBJ_LOADER_C_IMPLEMENTATION */

#endif /* TINOBJ_LOADER_C_H_ */
