<template>
  <pre class="logs">{{ text }}</pre>
</template>

<script setup>
defineProps({
  text: String,
});
</script>
