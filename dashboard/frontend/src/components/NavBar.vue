<script setup lang="ts">
// NavBar: vertical icon tabs for mode switching.
// SA (Spectrum Analyzer) is active. PN (Phase Noise) and AD (Allan Deviation) are future stubs.
</script>

<template>
  <nav class="flex flex-col items-center w-[60px] min-w-[60px] bg-gray-950 border-r border-gray-800 py-4 gap-3">
    <!-- SA — active -->
    <button
      class="w-10 h-10 rounded-lg bg-blue-600 text-white flex items-center justify-center text-xs font-bold hover:bg-blue-500 transition-colors"
      title="Spectrum Analyzer"
    >
      SA
    </button>

    <!-- PN — stub -->
    <button
      class="w-10 h-10 rounded-lg bg-gray-800 text-gray-500 flex items-center justify-center text-xs font-bold cursor-not-allowed"
      title="Phase Noise (coming soon)"
      disabled
    >
      PN
    </button>

    <!-- AD — stub -->
    <button
      class="w-10 h-10 rounded-lg bg-gray-800 text-gray-500 flex items-center justify-center text-xs font-bold cursor-not-allowed"
      title="Allan Deviation (coming soon)"
      disabled
    >
      AD
    </button>
  </nav>
</template>
