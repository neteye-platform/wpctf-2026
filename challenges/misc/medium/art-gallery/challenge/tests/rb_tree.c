#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

#include "../rb_tree.h"

typedef struct {
    rb_tree_node_t node;
    int a;
} my_node_t;

typedef struct {
    my_node_t parent;
    int b;
} my_child_node_t;


int my_node_cmp(my_node_t* lhs, my_node_t* rhs) {
    return lhs->a - rhs->a;
}

int my_node_key_cmp(int* lhs, my_node_t* rhs) {
    return *lhs - rhs->a;
}

void test_base_case() {
    // Setup the tree
    rb_tree_t my_tree = {};
    rb_tree_alloc(&my_tree, 1000);

    my_node_t* first_node = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
    first_node->a = 42;

    my_child_node_t* second_node = (my_child_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_child_node_t));
    second_node->parent.a = 43;
    second_node->b = 44;

    // insert the nodes.
    rb_tree_node_insert(&my_tree, (rb_tree_node_t*) first_node, (compare_fn) my_node_cmp);
    assert(my_tree.root == (void*) first_node);

    rb_tree_node_insert(&my_tree, (rb_tree_node_t*) second_node, (compare_fn) my_node_cmp);
    assert(my_tree.root == (void*) first_node);
    assert(my_tree.root->right == (void*) second_node);

    // retrieve nodes again
    int key = 42;
    my_node_t* first_node_get = (my_node_t*) rb_tree_node_get(&my_tree, &key, (compare_fn) my_node_key_cmp);
    assert(first_node_get == first_node);

    int key2 = 43;
    my_node_t* second_node_get = (my_node_t*) rb_tree_node_get(&my_tree, &key2, (compare_fn) my_node_key_cmp);
    assert(second_node_get == second_node_get);

    // Try getting non-existing nodes
    int key3 = 44;
    my_node_t* greater_node_get = (my_node_t*) rb_tree_node_get(&my_tree, &key3, (compare_fn) my_node_key_cmp);
    assert(greater_node_get == NULL);

    int key4 = 44;
    my_node_t* lesser_node_get = (my_node_t*) rb_tree_node_get(&my_tree, &key4, (compare_fn) my_node_key_cmp);
    assert(lesser_node_get == NULL);

    // free the first node, assert that the
    rb_tree_node_free(&my_tree, (rb_tree_node_t*) first_node);
    assert(my_tree.free_list == my_tree.backing_store);
    assert(my_tree.free_list->next == NULL);
    assert(my_tree.free_list->size >= sizeof(my_node_t));

    rb_tree_node_free(&my_tree, (rb_tree_node_t*) second_node);
    assert(my_tree.free_list != NULL);
    assert(my_tree.free_list->next == my_tree.backing_store);
    assert(my_tree.free_list->size >= sizeof(my_child_node_t));

    rb_tree_free(&my_tree);
}

size_t assert_rb_tree_invariants(const rb_tree_node_t* node, const my_node_t* lower_bound, const my_node_t* upper_bound, rb_tree_color_t parent_color, size_t* node_count) {
    if (node == NULL) {
        return 1;
    }

    const my_node_t* current = (const my_node_t*) node;
    assert(lower_bound == NULL || current->a > lower_bound->a);
    assert(upper_bound == NULL || current->a < upper_bound->a);
    assert(node->color == RB_TREE_RED || node->color == RB_TREE_BLACK);
    assert(parent_color != RB_TREE_RED || node->color == RB_TREE_BLACK);

    size_t left_black_height = assert_rb_tree_invariants(node->left, lower_bound, current, node->color, node_count);
    size_t right_black_height = assert_rb_tree_invariants(node->right, current, upper_bound, node->color, node_count);
    assert(left_black_height == right_black_height);

    (*node_count)++;
    return left_black_height + (node->color == RB_TREE_BLACK);
}

void test_rotation(int* values, int count) {
    rb_tree_t my_tree = {};
    rb_tree_alloc(&my_tree, 1000);

    my_node_t* nodes[3];
    for (size_t i = 0; i < (size_t) count; i++) {
        nodes[i] = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
        nodes[i]->a = values[i];
        rb_tree_node_insert(&my_tree, (rb_tree_node_t*) nodes[i], (compare_fn) my_node_cmp);
    }

    assert(my_tree.root == NULL || my_tree.root->color == RB_TREE_BLACK);
    size_t node_count = 0;
    assert_rb_tree_invariants(my_tree.root, NULL, NULL, RB_TREE_BLACK, &node_count);
    assert(node_count == (size_t) count);

    rb_tree_free(&my_tree);
}

void test_rotations(void) {
    // Left-left rotation.
    int left_left[] = {30, 20, 10};
    test_rotation(left_left, 3);

    // Right-right rotation.
    int right_right[] = {10, 20, 30};
    test_rotation(right_right, 3);

    // Left-right rotation.
    int left_right[] = {30, 10, 20};
    test_rotation(left_right, 3);

    // Right-left rotation.
    int right_left[] = {10, 30, 20};
    test_rotation(right_left, 3);
}

void test_deep(void) {
    const size_t NUM_ITEMS = 1000;
    const int SEED = 42;

    rb_tree_t my_tree = {};
    rb_tree_alloc(&my_tree, 1000000);

    srand(SEED);
    for (size_t i = 0; i <= NUM_ITEMS; i++) {
        my_node_t* node = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
        node->a = rand();
        int success = rb_tree_node_insert(&my_tree, (rb_tree_node_t*) node, (compare_fn) my_node_cmp);
        assert(success);

        size_t node_counter = 0;
        assert_rb_tree_invariants(my_tree.root, NULL, NULL, RB_TREE_BLACK, &node_counter);
        assert(node_counter == i + 1);
    }

    srand(SEED);
    for (size_t i = NUM_ITEMS; i > 0; i--) {
        int key = rand();
        int success = rb_tree_node_remove(&my_tree, &key, (compare_fn) my_node_key_cmp);
        assert(success);

        size_t node_counter = 0;
        assert_rb_tree_invariants(my_tree.root, NULL, NULL, RB_TREE_BLACK, &node_counter);
        assert(node_counter == i);
    }

    rb_tree_free(&my_tree);
}

// This test proves the viability of an exploit for the CTF. It is deliberately having a use-after-free.
void test_exploit_viability() {
    // Setup the tree
    rb_tree_t my_tree = {};
    rb_tree_alloc(&my_tree, 1000);

    my_node_t* first_node = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
    first_node->a = 42;

    my_node_t* second_node = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
    second_node->a = 43;

    rb_tree_node_insert(&my_tree, (rb_tree_node_t*) first_node, (compare_fn) my_node_cmp);
    rb_tree_node_insert(&my_tree, (rb_tree_node_t*) second_node, (compare_fn) my_node_cmp);
    rb_tree_node_remove(&my_tree, &first_node->a, (compare_fn) my_node_key_cmp);

    my_node_t* third_node = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
    third_node->a = 44;

    rb_tree_node_insert(&my_tree, (rb_tree_node_t*) third_node, (compare_fn) my_node_cmp);
    assert(first_node->a == third_node->a);
    assert(third_node->node.color == RB_TREE_RED);

    rb_tree_free(&my_tree);
}

typedef struct {
    int values[64];
    size_t count;
} visit_ctx_t;

void collect_visit(rb_tree_node_t* node, void* ctx) {
    visit_ctx_t* visit = (visit_ctx_t*) ctx;
    assert(visit->count < sizeof(visit->values) / sizeof(visit->values[0]));
    visit->values[visit->count++] = ((my_node_t*) node)->a;
}

void test_for_each(void) {
    rb_tree_t my_tree = {};
    rb_tree_alloc(&my_tree, 10000);

    // Empty tree: nothing is visited.
    visit_ctx_t visit = {0};
    rb_tree_for_each(&my_tree, collect_visit, &visit);
    assert(visit.count == 0);

    // Insert in a scrambled order, iteration has to be sorted.
    const int NUM_ITEMS = 50;
    for (int i = 0; i < NUM_ITEMS; i++) {
        my_node_t* node = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
        node->a = (i * 17) % NUM_ITEMS;
        int success = rb_tree_node_insert(&my_tree, (rb_tree_node_t*) node, (compare_fn) my_node_cmp);
        assert(success);
    }

    visit = (visit_ctx_t) {0};
    rb_tree_for_each(&my_tree, collect_visit, &visit);
    assert(visit.count == (size_t) NUM_ITEMS);
    for (int i = 0; i < NUM_ITEMS; i++) {
        assert(visit.values[i] == i);
    }

    // Remove every odd key: only the even keys remain, still in order.
    for (int key = 1; key < NUM_ITEMS; key += 2) {
        int success = rb_tree_node_remove(&my_tree, &key, (compare_fn) my_node_key_cmp);
        assert(success);
    }

    visit = (visit_ctx_t) {0};
    rb_tree_for_each(&my_tree, collect_visit, &visit);
    assert(visit.count == (size_t) NUM_ITEMS / 2);
    for (size_t i = 0; i < visit.count; i++) {
        assert(visit.values[i] == (int) i * 2);
    }

    // Remove everything: nothing is visited anymore.
    for (int key = 0; key < NUM_ITEMS; key += 2) {
        int success = rb_tree_node_remove(&my_tree, &key, (compare_fn) my_node_key_cmp);
        assert(success);
    }

    visit = (visit_ctx_t) {0};
    rb_tree_for_each(&my_tree, collect_visit, &visit);
    assert(visit.count == 0);

    rb_tree_free(&my_tree);
}

void test_full_store(void) {
    // Fit exactly a few nodes.
    const size_t NODES = 4;
    const size_t alignment = _Alignof(max_align_t);
    const size_t node_size = (sizeof(my_node_t) + alignment - 1) / alignment * alignment;

    rb_tree_t my_tree = {};
    rb_tree_alloc(&my_tree, node_size * NODES);

    my_node_t* nodes[4];
    for (size_t i = 0; i < NODES; i++) {
        nodes[i] = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
        assert(nodes[i] != NULL);
        nodes[i]->a = (int) i;
        int success = rb_tree_node_insert(&my_tree, (rb_tree_node_t*) nodes[i], (compare_fn) my_node_cmp);
        assert(success);
    }

    // The store is full: allocation fails and the failure propagates through insert.
    my_node_t* extra = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
    assert(extra == NULL);
    assert(rb_tree_node_insert(&my_tree, (rb_tree_node_t*) extra, (compare_fn) my_node_cmp) == 0);

    // The tree is unharmed.
    size_t node_count = 0;
    assert_rb_tree_invariants(my_tree.root, NULL, NULL, RB_TREE_BLACK, &node_count);
    assert(node_count == NODES);

    // Removing a node frees up space again.
    int key = 2;
    int success = rb_tree_node_remove(&my_tree, &key, (compare_fn) my_node_key_cmp);
    assert(success);

    extra = (my_node_t*) rb_tree_node_alloc(&my_tree, sizeof(my_node_t));
    assert(extra != NULL);
    extra->a = 10;
    success = rb_tree_node_insert(&my_tree, (rb_tree_node_t*) extra, (compare_fn) my_node_cmp);
    assert(success);

    // And it is full again.
    assert(rb_tree_node_alloc(&my_tree, sizeof(my_node_t)) == NULL);

    node_count = 0;
    assert_rb_tree_invariants(my_tree.root, NULL, NULL, RB_TREE_BLACK, &node_count);
    assert(node_count == NODES);

    rb_tree_free(&my_tree);
}

int main(void) {
    test_base_case();
    test_rotations();
    test_deep();
    test_exploit_viability();
    test_for_each();
    test_full_store();
}
