<script setup lang="ts">
import { STATUS } from '../api'
defineProps<{ s: string }>()
</script>
<template><span class="rounded px-1.5 py-0.5 text-xs whitespace-nowrap" :class="STATUS[s]?.[1]">{{ STATUS[s]?.[0] ?? s }}</span></template>
