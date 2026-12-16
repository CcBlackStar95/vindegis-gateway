<template>
  <EmptyState :title="t('errors.notFound')" :description="t('errors.notFoundHint')">
    <RouterLink to="/" class="back">{{ t("common.back") }}</RouterLink>
  </EmptyState>
</template>

<script setup>
import { useI18n } from "vue-i18n";
import { RouterLink } from "vue-router";

import EmptyState from "@/components/EmptyState.vue";

const { t } = useI18n();
</script>

<style scoped lang="scss">
.back {
  color: var(--accent);
  font-size: 12.5px;
}
</style>
