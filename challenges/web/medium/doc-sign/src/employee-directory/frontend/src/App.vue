<script setup lang="ts">
import { onMounted, ref } from "vue";
import { fetchEmployees } from "./api";
import EmployeeSearch from "./components/EmployeeSearch.vue";
import OrgChart from "./components/OrgChart.vue";
import type { Employee, Filters } from "./types";

const employees = ref<Employee[]>([]);
const loading = ref(false);
const error = ref<string | null>(null);

async function load(filters: Filters = {}) {
  loading.value = true;
  error.value = null;
  try {
    employees.value = await fetchEmployees(filters);
  } catch (err) {
    error.value = err instanceof Error ? err.message : "failed to load employees";
  } finally {
    loading.value = false;
  }
}

onMounted(() => load());
</script>

<template>
  <main>
    <h1>Federal Organization — Employee Directory</h1>
    <EmployeeSearch @search="load" />
    <p v-if="loading">Loading…</p>
    <p v-else-if="error" class="error">{{ error }}</p>
    <OrgChart v-else :employees="employees" />
  </main>
</template>

<style scoped>
main {
  max-width: 760px;
  margin: 2rem auto;
  padding: 0 1rem;
  font-family: system-ui, sans-serif;
  color: #222;
}
h1 {
  font-size: 1.4rem;
}
.error {
  color: #b00020;
}
</style>
