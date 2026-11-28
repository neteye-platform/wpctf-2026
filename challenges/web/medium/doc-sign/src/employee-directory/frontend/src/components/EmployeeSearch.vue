<script setup lang="ts">
import { reactive } from "vue";
import type { Filters } from "../types";

const emit = defineEmits<{
  search: [filters: Filters];
}>();

// The backend accepts a filter for every column, including phone, but
// this form only exposes the non-sensitive ones -- phone filtering stays
// reachable via the API, just not surfaced as a UI input.
const form = reactive<Filters>({
  name: "",
  title: "",
  department: "",
});

function onSubmit() {
  emit("search", { ...form });
}

function onReset() {
  form.name = "";
  form.title = "";
  form.department = "";
  emit("search", {});
}
</script>

<template>
  <form class="search" @submit.prevent="onSubmit">
    <label>
      Name
      <input v-model="form.name" type="text" placeholder="starts with…" />
    </label>
    <label>
      Title
      <input v-model="form.title" type="text" placeholder="starts with…" />
    </label>
    <label>
      Department
      <input v-model="form.department" type="text" placeholder="starts with…" />
    </label>
    <div class="actions">
      <button type="submit">Search</button>
      <button type="button" @click="onReset">Reset</button>
    </div>
  </form>
</template>

<style scoped>
.search {
  display: flex;
  flex-wrap: wrap;
  gap: 0.75rem;
  align-items: end;
  margin-bottom: 1rem;
}
label {
  display: flex;
  flex-direction: column;
  font-size: 0.8rem;
  color: #333;
}
input {
  padding: 0.4rem;
  border: 1px solid #ccc;
  border-radius: 4px;
}
.actions {
  display: flex;
  gap: 0.5rem;
}
button {
  padding: 0.45rem 0.9rem;
  border: 1px solid #ccc;
  border-radius: 4px;
  background: #fff;
  cursor: pointer;
}
</style>
