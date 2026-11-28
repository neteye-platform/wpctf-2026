<script setup lang="ts">
// Recursive tree node. `<script setup>` components can invoke themselves
// in the template via their own filename, so no self-import is needed --
// Vue infers the component's name from OrgChartNode.vue.
import type { Employee } from "../types";

const props = defineProps<{
  employee: Employee;
  allEmployees: Employee[];
}>();

const children = props.allEmployees.filter((e) => e.managerId === props.employee.id);
</script>

<template>
  <li class="node">
    <div class="card">
      <strong>{{ employee.name }}</strong>
      <span class="title">{{ employee.title }}</span>
      <span class="department">{{ employee.department }}</span>
    </div>
    <ul v-if="children.length" class="children">
      <OrgChartNode
        v-for="child in children"
        :key="child.id"
        :employee="child"
        :all-employees="allEmployees"
      />
    </ul>
  </li>
</template>

<style scoped>
.node {
  list-style: none;
}
.card {
  display: inline-flex;
  flex-direction: column;
  padding: 0.5rem 0.75rem;
  margin: 0.25rem 0;
  border: 1px solid #ccc;
  border-radius: 6px;
  background: #fafafa;
}
.title,
.department {
  font-size: 0.8rem;
  color: #555;
}
.children {
  margin: 0.5rem 0 0.5rem 1.5rem;
  padding-left: 1rem;
  border-left: 1px dashed #ccc;
}
</style>
