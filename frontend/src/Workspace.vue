<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import Overview from './Overview.vue'
import Matrix from './Matrix.vue'
import Match from './Match.vue'
import Catalog from './Catalog.vue'
import Decision from './Decision.vue'
import Operations from './Operations.vue'

const route = useRoute()
const view = computed(() => String(route.name))
const projects = ['overview','focus','project','inventory']
const decisions = ['compare','prices','budget','negotiation','saved','changes']
</script>
<template>
  <Overview v-if="projects.includes(view)" :key="view+'-'+String(route.params.id||'')" :view="view" :id="route.params.id?String(route.params.id):undefined"/>
  <Matrix v-else-if="view==='matrix'"/>
  <Match v-else-if="view==='match'"/>
  <Catalog v-else-if="view==='projects'"/>
  <Decision v-else-if="decisions.includes(view)" :key="view" :view="view"/>
  <Operations v-else :key="view" :view="view"/>
</template>
