<script setup lang="ts">
import { onMounted, ref } from "vue";
import {
  downloadUrl,
  fetchDocuments,
  fetchEmployees,
  signDocument,
  UnauthorizedError,
  uploadDocument,
} from "../api";
import { isSubscribed, pushSupported, subscribe, unsubscribe } from "../push";
import { canSign, canSubscribe, canUpload, type Employee, type SignDocument, type User } from "../types";

const props = defineProps<{ user: User }>();
const emit = defineEmits<{ logout: []; expired: [] }>();

const documents = ref<SignDocument[]>([]);
const loading = ref(true);
const error = ref("");
const busy = ref(false);
const notifications = ref(false);
const employees = ref<Employee[]>([]);
const recipient = ref("");
const file = ref<File | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);
const showNotifications = canSubscribe(props.user.role) && pushSupported();

const ROLE_LABELS = { employee: "Employee", team_leader: "Team leader", hr_manager: "HR manager" };

async function run(action: () => Promise<void>) {
  error.value = "";
  busy.value = true;
  try {
    await action();
  } catch (e) {
    if (e instanceof UnauthorizedError) emit("expired");
    else error.value = (e as Error).message;
  } finally {
    busy.value = false;
  }
}

const reload = async () => {
  documents.value = await fetchDocuments();
};

onMounted(async () => {
  await run(async () => {
    await reload();
    if (canUpload(props.user.role)) employees.value = await fetchEmployees();
    if (showNotifications) notifications.value = await isSubscribed();
  });
  loading.value = false;
});

const onFile = (ev: Event) => {
  file.value = (ev.target as HTMLInputElement).files?.[0] ?? null;
};

async function upload() {
  const selected = file.value;
  if (!selected) return;
  await run(async () => {
    try {
      await uploadDocument(selected, recipient.value);
    } finally {
      await reload();
    }
  });
  file.value = null;
  if (fileInput.value) fileInput.value.value = "";
}

const toggleNotifications = () =>
  run(async () => {
    if (notifications.value) await unsubscribe();
    else await subscribe();
    notifications.value = await isSubscribed();
  });

const sign = (doc: SignDocument) =>
  run(async () => {
    await signDocument(doc.id);
    await reload();
  });

const fmtSize = (n: number) => (n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1)} KB`);
const fmtDate = (iso: string) => iso.slice(0, 10);
</script>

<template>
  <header class="bar">
    <strong class="logo">doc-sign<span class="blink">_</span></strong>
    <span class="who">{{ user.name }} · {{ ROLE_LABELS[user.role] }}</span>
    <button class="secondary" @click="emit('logout')">Sign out</button>
  </header>
  <main class="docs">
    <div class="head">
      <h1 class="heading" data-content="Documents" style="margin-right: auto">Documents</h1>
      <button
        v-if="showNotifications"
        class="secondary"
        :disabled="busy"
        @click="toggleNotifications"
      >
        {{ notifications ? "Disable notifications" : "Enable notifications" }}
      </button>
    </div>
    <form v-if="canUpload(user.role)" class="upload terminal-panel" @submit.prevent="upload">
      <label>
        File
        <input ref="fileInput" type="file" required :disabled="busy" @change="onFile" />
      </label>
      <label>
        Recipient
        <select v-model="recipient" :disabled="busy">
          <option value="">Nobody</option>
          <option v-for="e in employees" :key="e.sub" :value="e.sub">{{ e.name }}</option>
        </select>
      </label>
      <button type="submit" :disabled="busy || !file">Upload</button>
    </form>
    <p v-if="error" class="err">{{ error }}</p>
    <p v-if="loading">Loading…</p>
    <p v-else-if="documents.length === 0">No documents.</p>
    <div v-else class="table-wrap">
    <table>
      <thead>
        <tr><th>File</th><th>Size</th><th>Uploaded</th><th>Status</th><th></th></tr>
      </thead>
      <tbody>
        <tr v-for="doc in documents" :key="doc.id">
          <td>{{ doc.filename }}</td>
          <td>{{ fmtSize(doc.size) }}</td>
          <td>{{ fmtDate(doc.createdAt) }}</td>
          <td>
            <span class="badge" :class="doc.signed ? 'signed' : 'pending'">
              {{ doc.signed ? "signed" : "pending" }}
            </span>
          </td>
          <td class="actions">
            <a :href="downloadUrl(doc.id)" download>Download</a>
            <button v-if="canSign(user.role) && !doc.signed" :disabled="busy" @click="sign(doc)">
              Sign
            </button>
          </td>
        </tr>
      </tbody>
    </table>
    </div>
  </main>
</template>

<style scoped>
.bar { display: flex; align-items: center; gap: 1rem; padding: 0.75rem 1.5rem; border-bottom: 1px solid rgb(255 43 161 / 30%); background: rgb(255 43 161 / 10%); }
.logo { white-space: nowrap; color: var(--color-terminal-main); font-family: 'W95FA', monospace; font-size: 1.5rem; font-weight: 400; text-shadow: 0 0 4px var(--color-terminal-text); }
.who { margin-left: auto; color: var(--color-terminal-text); }
.docs { max-width: 60rem; margin: 2rem auto; padding: 0 1rem; }
.head { display: flex; gap: 0.75rem; align-items: center; justify-content: space-between; margin-bottom: 1.5rem; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; border: 1px solid rgb(255 43 161 / 30%); background: rgb(255 43 161 / 5%); }
th, td { white-space: nowrap; text-align: left; padding: 0.6rem 1rem; border-bottom: 1px solid rgb(255 43 161 / 20%); }
th { color: var(--color-terminal-text); font-weight: 400; text-transform: uppercase; }
td { color: var(--color-terminal-main); }
.actions { display: flex; gap: 0.75rem; align-items: center; justify-content: flex-end; }
.actions button { min-height: 2rem; padding: 0.25rem 0.75rem; }
.badge { padding: 0 0.5rem; border: 1px solid currentColor; text-transform: uppercase; }
.badge.signed { color: var(--color-cyan); }
.badge.pending { color: var(--color-terminal-glow); }
.upload { display: flex; flex-wrap: wrap; gap: 1rem; align-items: flex-end; margin: 1rem 0; }
.upload label { display: flex; flex-direction: column; gap: 0.25rem; color: var(--color-terminal-text); }
.upload button { margin-left: auto; }
.err { color: var(--color-coral); }
</style>
