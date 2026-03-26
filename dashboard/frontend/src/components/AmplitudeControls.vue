<script setup lang="ts">
defineProps<{
  refLevel: number
  divDb: number
}>()

const emit = defineEmits<{
  'update:refLevel': [value: number]
  'update:divDb': [value: number]
}>()
</script>

<template>
  <div class="space-y-3">
    <h3 class="text-xs font-semibold text-gray-400 uppercase tracking-wider">Amplitude</h3>

    <!-- Ref Level (dBm) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Ref Level (dBm)</label>
      <input
        type="number"
        :value="refLevel"
        @input="emit('update:refLevel', parseFloat(($event.target as HTMLInputElement).value) || 0)"
        step="5"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>

    <!-- Div (dB per division) -->
    <div>
      <label class="block text-xs text-gray-400 mb-1">Div (dB)</label>
      <input
        type="number"
        :value="divDb"
        @input="emit('update:divDb', parseFloat(($event.target as HTMLInputElement).value) || 10)"
        step="1"
        min="1"
        class="w-full bg-gray-800 border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200 focus:outline-none focus:border-blue-500"
      />
    </div>
  </div>
</template>
