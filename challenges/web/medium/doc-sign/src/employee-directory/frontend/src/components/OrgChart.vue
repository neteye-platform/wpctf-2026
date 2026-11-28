<script setup lang="ts">
import { computed } from "vue";
import type { Employee } from "../types";
import OrgChartNode from "./OrgChartNode.vue";

const props = defineProps<{
  employees: Employee[];
}>();

// Roots are employees with no manager (or whose manager isn't in the
// current, possibly-filtered, result set).
const roots = computed(() =>
  props.employees.filter(
    (e) => e.managerId === null || !props.employees.some((m) => m.id === e.managerId),
  ),
);
</script>

<template>
  <ul class="org-chart">
    <OrgChartNode
      v-for="employee in roots"
      :key="employee.id"
      :employee="employee"
      :all-employees="employees"
    />
  </ul>
  <p v-if="employees.length === 0" class="empty">No employees match the current filters.</p>
</template>

<style scoped>
.org-chart {
  padding: 0;
  margin: 0;
}
.empty {
  color: #777;
  font-style: italic;
}
</style>
