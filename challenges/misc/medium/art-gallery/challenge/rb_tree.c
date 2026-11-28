#include <stddef.h>
#include <stdlib.h>
#include <assert.h>
#include <string.h>

#include "rb_tree.h"

void rb_tree_alloc(rb_tree_t* tree, const size_t buffer_size) {
    *tree = (rb_tree_t) {0};
    tree->backing_store = malloc(buffer_size);
    assert(tree->backing_store != NULL);
    tree->buffer_size = buffer_size;
}

void rb_tree_free(rb_tree_t* tree) {
    free(tree->backing_store);
    *tree = (rb_tree_t) {0};
}

rb_tree_node_t* rb_tree_node_alloc(rb_tree_t* tree, const size_t node_size) {
    assert(tree->backing_store != NULL);

    // Make sure the types are aligned properly
    size_t alignment = _Alignof(max_align_t);
    size_t remainder = node_size % alignment;
    size_t padding = remainder ? alignment - remainder : 0;
    size_t alloc_size = node_size + padding;

    rb_tree_node_t* place;

    // re-use a previous place if possible
    rb_tree_free_list_t** parent = &tree->free_list;
    rb_tree_free_list_t* next = tree->free_list;
    while (next != NULL) {
        if (next->size >= alloc_size) {
            *parent = next->next;
            place = (rb_tree_node_t*) next;
            goto return_place;
        }
        next = next->next;
        parent = &(*parent)->next;
    }

    // allocate a new place and bump the tracing pointer
    if (tree->buffer_size - tree->buffer_used < alloc_size) {
        return NULL;
    }
    place = tree->backing_store + tree->buffer_used;
    tree->buffer_used += alloc_size;

    // Initialize place and return
    return_place:
    *place = (rb_tree_node_t) {
        .size = alloc_size,
        .color = RB_TREE_RED,
    };
    return place;
}

void rb_tree_node_free(rb_tree_t* tree, rb_tree_node_t* node) {
    assert(sizeof(rb_tree_free_list_t) <= node->size);

    size_t size = node->size;
    memset(node, 0, size);
    rb_tree_free_list_t* link = (rb_tree_free_list_t*) node;
    link->size = size;
    link->next = tree->free_list;
    tree->free_list = link;
}

static int rb_tree_is_red(const rb_tree_node_t* node) {
    return node != NULL && node->color == RB_TREE_RED;
}

static int rb_tree_needs_recolor(const rb_tree_node_t* node) {
    return rb_tree_is_red(node->left) && rb_tree_is_red(node->right);
}

static int rb_tree_needs_right_rotation(const rb_tree_node_t* node) {
    return rb_tree_is_red(node->left) &&
           (rb_tree_is_red(node->left->left) || rb_tree_is_red(node->left->right));
}

static int rb_tree_needs_left_rotation(const rb_tree_node_t* node) {
    return rb_tree_is_red(node->right) &&
           (rb_tree_is_red(node->right->left) || rb_tree_is_red(node->right->right));
}

static int rb_tree_is_left_right_case(const rb_tree_node_t* node) {
    return rb_tree_is_red(node->left->right);
}

static int rb_tree_is_right_left_case(const rb_tree_node_t* node) {
    return rb_tree_is_red(node->right->left);
}

rb_tree_node_t* rb_tree_rotate_left(rb_tree_node_t* node) {
    rb_tree_node_t* pivot = node->right;
    node->right = pivot->left;
    pivot->left = node;
    return pivot;
}

static rb_tree_node_t* rb_tree_rotate_right(rb_tree_node_t* node) {
    rb_tree_node_t* pivot = node->left;
    node->left = pivot->right;
    pivot->right = node;
    return pivot;
}

static void rb_tree_rebalance(rb_tree_node_t** root) {
    rb_tree_node_t* node = *root;

    if (rb_tree_needs_recolor(node)) {
        node->color = RB_TREE_RED;
        node->left->color = RB_TREE_BLACK;
        node->right->color = RB_TREE_BLACK;
    } else if (rb_tree_needs_right_rotation(node)) {
        if (rb_tree_is_left_right_case(node)) {
            node->left = rb_tree_rotate_left(node->left);
        }
        *root = rb_tree_rotate_right(node);
        (*root)->color = RB_TREE_BLACK;
        (*root)->right->color = RB_TREE_RED;
    } else if (rb_tree_needs_left_rotation(node)) {
        if (rb_tree_is_right_left_case(node)) {
            node->right = rb_tree_rotate_right(node->right);
        }
        *root = rb_tree_rotate_left(node);
        (*root)->color = RB_TREE_BLACK;
        (*root)->left->color = RB_TREE_RED;
    }
}

// The left subtree of `*root` lost one black node. Restores the invariants and
// returns 1 if the whole subtree is still one black node short.
static int rb_tree_fix_left_shrink(rb_tree_node_t** root) {
    rb_tree_node_t* node = *root;
    rb_tree_node_t* sibling = node->right;

    if (rb_tree_is_red(sibling)) {
        // Red sibling: rotate it up, so the short side gets a black sibling.
        *root = rb_tree_rotate_left(node);
        sibling->color = RB_TREE_BLACK;
        node->color = RB_TREE_RED;
        rb_tree_fix_left_shrink(&sibling->left);
        return 0;
    }

    if (!rb_tree_is_red(sibling->left) && !rb_tree_is_red(sibling->right)) {
        // Black sibling with black children: shorten the sibling and push the problem up.
        sibling->color = RB_TREE_RED;
        if (node->color == RB_TREE_RED) {
            node->color = RB_TREE_BLACK;
            return 0;
        }
        return 1;
    }

    if (!rb_tree_is_red(sibling->right)) {
        // Only the inner nephew is red: rotate it to the outside first.
        node->right = rb_tree_rotate_right(sibling);
        node->right->color = RB_TREE_BLACK;
        sibling->color = RB_TREE_RED;
        sibling = node->right;
    }

    *root = rb_tree_rotate_left(node);
    sibling->color = node->color;
    node->color = RB_TREE_BLACK;
    sibling->right->color = RB_TREE_BLACK;
    return 0;
}

// Mirror of `rb_tree_fix_left_shrink`.
static int rb_tree_fix_right_shrink(rb_tree_node_t** root) {
    rb_tree_node_t* node = *root;
    rb_tree_node_t* sibling = node->left;

    if (rb_tree_is_red(sibling)) {
        *root = rb_tree_rotate_right(node);
        sibling->color = RB_TREE_BLACK;
        node->color = RB_TREE_RED;
        rb_tree_fix_right_shrink(&sibling->right);
        return 0;
    }

    if (!rb_tree_is_red(sibling->left) && !rb_tree_is_red(sibling->right)) {
        sibling->color = RB_TREE_RED;
        if (node->color == RB_TREE_RED) {
            node->color = RB_TREE_BLACK;
            return 0;
        }
        return 1;
    }

    if (!rb_tree_is_red(sibling->left)) {
        node->left = rb_tree_rotate_left(sibling);
        node->left->color = RB_TREE_BLACK;
        sibling->color = RB_TREE_RED;
        sibling = node->left;
    }

    *root = rb_tree_rotate_right(node);
    sibling->color = node->color;
    node->color = RB_TREE_BLACK;
    sibling->left->color = RB_TREE_BLACK;
    return 0;
}

static int rb_tree_node_insert_inner(rb_tree_node_t** parent, rb_tree_node_t* node, const compare_fn cmp) {
    if (*parent == NULL) {
        *parent = node;
        return 1;
    }

    int insert_successful = 0;
    int result = cmp(*parent, node);
    if (result < 0) {
        insert_successful = rb_tree_node_insert_inner(&(*parent)->right, node, cmp);
    } else if (result > 0) {
        insert_successful = rb_tree_node_insert_inner(&(*parent)->left, node, cmp);
    } else {
        return 0;
    }

    if (insert_successful) {
        rb_tree_rebalance(parent);
    }
    return insert_successful;
}

int rb_tree_node_insert(rb_tree_t* tree, rb_tree_node_t* node, const compare_fn cmp) {
    // Allows passing the result of a failed `rb_tree_node_alloc` straight through.
    if (node == NULL) {
        return 0;
    }

    int insert_successful = rb_tree_node_insert_inner(&tree->root, node, cmp);
    if (insert_successful) {
        tree->root->color = RB_TREE_BLACK;
    }
    return insert_successful;
}

// `shrunk` is set to 1 if the black height of `*node` decreased.
static rb_tree_node_t* rb_tree_node_extract_leftmost_node(rb_tree_node_t** node, int* shrunk) {
    if ((*node)->left) {
        rb_tree_node_t* left_most_node = rb_tree_node_extract_leftmost_node(&(*node)->left, shrunk);
        if (*shrunk) {
            *shrunk = rb_tree_fix_left_shrink(node);
        }
        return left_most_node;
    }

    rb_tree_node_t* left_most_node = *node;
    *node = (*node)->right;
    left_most_node->right = NULL;

    if (*node) {
        // The only possible child is red: recolor it to keep the black height.
        (*node)->color = RB_TREE_BLACK;
        *shrunk = 0;
    } else {
        *shrunk = left_most_node->color == RB_TREE_BLACK;
    }

    return left_most_node;
}

// Unlinks `*node` and returns 1 if the black height of `*node` decreased.
static int rb_tree_node_remove_logic(rb_tree_node_t** node) {
    if ((*node)->left && (*node)->right) {
        int shrunk = 0;
        rb_tree_node_t* successor = rb_tree_node_extract_leftmost_node(&(*node)->right, &shrunk);
        successor->left = (*node)->left;
        successor->right = (*node)->right;
        successor->color = (*node)->color;
        *node = successor;
        return shrunk && rb_tree_fix_right_shrink(node);
    } else if (((*node)->left == NULL) ^ ((*node)->right == NULL)) {
        // Node has exactly one child: replace the with the child and set it to black.
        *node = (*node)->left ? (*node)->left : (*node)->right;
        (*node)->color = RB_TREE_BLACK;
        return 0;
    } else if ((*node)->color == RB_TREE_RED) {
        // Node has no children and is red: leaf nodes can be removed without problems
        *node = NULL;
        return 0;
    } else {
        // Black leaf node: the parent has to rebalance.
        *node = NULL;
        return 1;
    }
}

static rb_tree_node_t* rb_tree_node_remove_inner(rb_tree_node_t** node, const void* key, const compare_fn cmp, int* shrunk) {
    if (*node == NULL) {
        return NULL;
    }

    rb_tree_node_t* removed_node = NULL;
    int result = cmp(key, *node);
    if (result < 0) {
        removed_node = rb_tree_node_remove_inner(&(*node)->left, key, cmp, shrunk);
        if (*shrunk) {
            *shrunk = rb_tree_fix_left_shrink(node);
        }
    } else if (result > 0) {
        removed_node = rb_tree_node_remove_inner(&(*node)->right, key, cmp, shrunk);
        if (*shrunk) {
            *shrunk = rb_tree_fix_right_shrink(node);
        }
    } else {
        removed_node = *node;
        *shrunk = rb_tree_node_remove_logic(node);
    }

    return removed_node;
}

int rb_tree_node_remove(rb_tree_t* tree, const void* key, const compare_fn cmp) {
    int shrunk = 0;
    rb_tree_node_t* node = rb_tree_node_remove_inner(&tree->root, key, cmp, &shrunk);
    if (node) {
        rb_tree_node_free(tree, node);
    }

    return node != NULL;
}

static rb_tree_node_t* rb_tree_node_get_inner(rb_tree_node_t* node, const void* key, const compare_fn cmp) {
    if (node == NULL) {
        return NULL;
    }

    int result = cmp(key, node);
    if (result < 0) {
        return rb_tree_node_get_inner(node->left, key, cmp);
    } else if (result > 0 ) {
        return rb_tree_node_get_inner(node->right, key, cmp);
    } else {
        return node;
    }
}

rb_tree_node_t* rb_tree_node_get(rb_tree_t* tree, const void* key, const compare_fn cmp) {
    return rb_tree_node_get_inner(tree->root, key, cmp);
}

// The recursion depth is bound by the height of the tree, which is O(log n).
static void rb_tree_for_each_inner(rb_tree_node_t* node, const rb_tree_visit_fn fn, void* ctx) {
    if (node == NULL) {
        return;
    }

    rb_tree_for_each_inner(node->left, fn, ctx);
    fn(node, ctx);
    rb_tree_for_each_inner(node->right, fn, ctx);
}

void rb_tree_for_each(rb_tree_t* tree, const rb_tree_visit_fn fn, void* ctx) {
    rb_tree_for_each_inner(tree->root, fn, ctx);
}
