<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { EditorContent, useEditor } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import Paragraph from '@tiptap/extension-paragraph'
import Underline from '@tiptap/extension-underline'
import TextAlign from '@tiptap/extension-text-align'
import Table from '@tiptap/extension-table'
import TableRow from '@tiptap/extension-table-row'
import TableCell from '@tiptap/extension-table-cell'
import TableHeader from '@tiptap/extension-table-header'
import { api, fmt } from '../api'
import Badge from '../components/Badge.vue'

const props = defineProps<{ id: string }>()
const sec = ref<any>(null), versions = ref<any[]>([]), msg = ref(''), dirty = ref(false)
// 範本的「填寫說明」「表格標題」段落樣式，匯出 Word 時對應同名樣式
const StyledParagraph = Paragraph.extend({
  addAttributes: () => ({ style: { default: null, parseHTML: el => el.getAttribute('data-style'), renderHTML: a => a.style ? { 'data-style': a.style } : {} } }),
})
const editor = useEditor({
  extensions: [StarterKit.configure({ paragraph: false, heading: { levels: [2, 3, 4] } }), StyledParagraph, Underline,
    TextAlign.configure({ types: ['heading', 'paragraph'] }), Table.configure({ resizable: false }), TableRow, TableHeader, TableCell],
  onUpdate: () => { dirty.value = true },
})
async function load() {
  sec.value = await api(`/sections/${props.id}`)
  editor.value?.commands.setContent(sec.value.content, false)
  editor.value?.setEditable(sec.value.can.edit)
  versions.value = await api(`/sections/${props.id}/versions`)
  dirty.value = false
}
async function save(milestone = 'manual') {
  msg.value = ''
  try {
    const r = await api(`/sections/${props.id}/content`, { method: 'PUT', body: { base_ver: sec.value.current_ver, content: editor.value!.getJSON(), milestone } })
    msg.value = r.changed ? `已存成 v${r.ver}` : '內容沒有變更'
    await load()
  } catch (e: any) { msg.value = e.message }
}
const timer = setInterval(() => dirty.value && sec.value?.can.edit && save('auto'), 5 * 60_000)
onBeforeUnmount(() => { clearInterval(timer); editor.value?.destroy() })
const cmd = () => editor.value!.chain().focus()
load()
</script>

<template>
  <div v-if="sec" class="grid grid-cols-4 gap-4">
    <div class="col-span-3 space-y-2">
      <div class="card">
        <RouterLink :to="`/reports/${sec.report.id}`" class="text-xs text-blue-700 hover:underline">← {{ sec.report.title }}</RouterLink>
        <h1 class="text-lg font-bold">{{ sec.code }} {{ sec.title }} <Badge :s="sec.status" /></h1>
        <p v-if="sec.guide" class="text-xs text-slate-500 italic">{{ sec.guide }}</p>
      </div>
      <div v-if="sec.can.edit && editor" class="flex flex-wrap gap-1 text-sm">
        <button class="btn-ghost" @click="cmd().toggleBold().run()"><b>B</b></button>
        <button class="btn-ghost" @click="cmd().toggleItalic().run()"><i>I</i></button>
        <button class="btn-ghost" @click="cmd().toggleUnderline().run()"><u>U</u></button>
        <button class="btn-ghost" @click="cmd().toggleHeading({ level: 2 }).run()">標題 3</button>
        <button class="btn-ghost" @click="cmd().toggleHeading({ level: 3 }).run()">標題 4</button>
        <button class="btn-ghost" @click="cmd().toggleBulletList().run()">• 清單</button>
        <button class="btn-ghost" @click="cmd().toggleOrderedList().run()">1. 清單</button>
        <button class="btn-ghost" @click="cmd().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()">插入表格</button>
        <button class="btn-ghost" @click="cmd().addRowAfter().run()">+列</button>
        <button class="btn-ghost" @click="cmd().addColumnAfter().run()">+欄</button>
        <button class="btn-ghost" @click="cmd().deleteRow().run()">−列</button>
        <button class="btn ml-auto" :disabled="!dirty" @click="save()">儲存</button>
      </div>
      <p v-else class="text-xs text-slate-500">唯讀：你不是這一節的撰稿人，或這一節不在草稿狀態。</p>
      <p v-if="msg" class="text-sm text-slate-600">{{ msg }}</p>
      <div class="card"><EditorContent :editor="editor" /></div>
    </div>
    <aside class="card h-fit">
      <h2 class="font-bold text-sm mb-2">版本（目前 v{{ sec.current_ver }}）</h2>
      <ul class="text-xs space-y-1">
        <li v-for="v in versions" :key="v.ver">v{{ v.ver }}・{{ { template: '範本', manual: '手動', auto: '自動' }[v.milestone as string] ?? v.milestone }}・{{ v.created_by }}<br /><span class="text-slate-400">{{ fmt(v.created_at) }}</span></li>
      </ul>
    </aside>
  </div>
</template>
