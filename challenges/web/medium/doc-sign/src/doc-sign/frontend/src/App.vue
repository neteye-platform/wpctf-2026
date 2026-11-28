<script setup lang="ts">
import { onMounted, ref } from "vue";
import { establishSession, fetchMe, logout } from "./api";
import type { User } from "./types";
import LoginView from "./components/LoginView.vue";
import DocumentsView from "./components/DocumentsView.vue";

const user = ref<User | null>(null);
const loading = ref(true);
const error = ref("");

function takeIdTokenFromHash(): string | null {
  const hash = window.location.hash.replace(/^#/, "");
  const idToken = new URLSearchParams(hash).get("id_token");
  if (idToken) history.replaceState(null, "", window.location.pathname + window.location.search);
  return idToken;
}

onMounted(async () => {
  try {
    const idToken = takeIdTokenFromHash();
    user.value = idToken ? await establishSession(idToken) : await fetchMe();
  } catch (e) {
    error.value = (e as Error).message;
  } finally {
    loading.value = false;
  }
});

async function signOut() {
  await logout();
  user.value = null;
}
</script>

<template>
  <div class="crt">
    <p v-if="loading" class="status">Loading<span class="blink">_</span></p>
    <p v-else-if="error" class="status err">{{ error }}</p>
    <LoginView v-else-if="!user" />
    <DocumentsView v-else :user="user" @logout="signOut" @expired="user = null" />
  </div>
</template>

<style scoped>
.status { text-align: center; padding-top: 4rem; margin: 0; }
.err { color: var(--color-coral); }
</style>
