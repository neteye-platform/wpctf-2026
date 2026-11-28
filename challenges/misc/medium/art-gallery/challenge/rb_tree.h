#pragma once

#include <stddef.h>

typedef enum {
    RB_TREE_RED,
    RB_TREE_BLACK,
} rb_tree_color_t;

// The base of a rb_tree node. It needs to be the first field in your custom tree node.
typedef struct rb_tree_node_t rb_tree_node_t;
struct rb_tree_node_t {
    size_t size;
    rb_tree_color_t color;
    rb_tree_node_t* left;
    rb_tree_node_t* right;
};

// The free list tracks nodes that were freed from the tree to be re-used.
// They occupy the same memory as the node would. Since each node has to
// contain at least `rb_tree_node_t`, we always have enough storage for that.
typedef struct rb_tree_free_list_t rb_tree_free_list_t;
struct rb_tree_free_list_t{
    size_t size;
    rb_tree_free_list_t* next;
};

// The main type for the tree. Each tree **should** contain a homogeneous set
// of nodes, but it does also support heterogeneous elements, though that might
// lead to memory fragmentation.
typedef struct {
    void* backing_store;
    rb_tree_free_list_t* free_list;
    rb_tree_node_t* root;
    size_t buffer_size;
    size_t buffer_used;
} rb_tree_t;

// A function pointer to compare two nodes.
typedef int (*compare_fn)(const void*, const void*);

// Each tree needs to be initialized before it can be used.
void rb_tree_alloc(rb_tree_t* tree, const size_t buffer_size);
void rb_tree_free(rb_tree_t* tree);

// Allocates a new node on the tree. This does not yet insert it, so it can be
// initialized first. If the node is allocated, but not inserted, it needs to
// be manually freed. Returns NULL if the backing store is full.
rb_tree_node_t* rb_tree_node_alloc(rb_tree_t* tree, const size_t node_size);
void rb_tree_node_free(rb_tree_t* tree, rb_tree_node_t* node);

// Standard tree operations. The tree assumes the key to be part of the struct.
// Insert and remove return 1 on success and 0 if no change was made. Inserting
// NULL (e.g. a failed allocation) is a no-op that returns 0.
int rb_tree_node_insert(rb_tree_t* tree, rb_tree_node_t* node, const compare_fn cmp);
int rb_tree_node_remove(rb_tree_t* tree, const void* key, const compare_fn cmp);
rb_tree_node_t* rb_tree_node_get(rb_tree_t* tree, const void* key, const compare_fn cmp);

// A function pointer that is called for every node during `rb_tree_for_each`.
typedef void (*rb_tree_visit_fn)(rb_tree_node_t* node, void* ctx);

// Calls `fn(node, ctx)` for every node in the tree, in order of the tree's
// ordering (ascending according to the comparator used for insertion). This
// does not allocate. The tree must not be modified (no insert, remove or
// free) from within the callback or otherwise during the traversal: collect
// what you need first and modify the tree afterwards.
void rb_tree_for_each(rb_tree_t* tree, const rb_tree_visit_fn fn, void* ctx);
