<script setup lang="ts">
import { ref } from 'vue'
import { api, fmt, reportTypes, type ReportType } from '../api'
const list = ref<any[]>([]), detail = ref<any>(null), msg = ref('')
const form = ref<HTMLFormElement>(), cform = ref<HTMLFormElement>()
const cmsg = ref(''), cbusy = ref(false), cname = ref('')
const types = ref<ReportType[]>([]), tmsg = ref(''), newType = ref({ code: '', name: '', description: '' })
const activeTypes = () => types.value.filter(t => t.active)
const load = async () => { [list.value, types.value] = await Promise.all([api('/templates'), reportTypes()]) }
async function typeCall(f: () => Promise<any>, ok = '') {
  tmsg.value = ''
  try { await f(); tmsg.value = ok; await load() } catch (e: any) { tmsg.value = e.message }
}
const addType = () => typeCall(async () => {
  await api('/report-types', { body: newType.value }); newType.value = { code: '', name: '', description: '' }
}, '已新增類型')
const saveType = (t: ReportType) => typeCall(() => api(`/report-types/${t.code}`, { method: 'PUT', body: { name: t.name, description: t.description } }), '已儲存')
const toggleType = (t: ReportType) => typeCall(() => api(`/report-types/${t.code}`, { method: 'PUT', body: { active: !t.active } }))
const moveType = (i: number, d: number) => {
  const a = types.value[i], b = types.value[i + d]
  if (!a || !b) return
  typeCall(async () => {
    await api(`/report-types/${a.code}`, { method: 'PUT', body: { seq: b.seq } })
    await api(`/report-types/${b.code}`, { method: 'PUT', body: { seq: a.seq === b.seq ? a.seq + d : a.seq } })
  })
}
const delType = (t: ReportType) => { if (confirm(`刪除類型「${t.name}」？`)) typeCall(() => api(`/report-types/${t.code}`, { method: 'DELETE' }), '已刪除') }
async function upload() {
  msg.value = ''
  try { const t = await api('/templates/import', { body: new FormData(form.value) }); msg.value = `已匯入：${t.counts.chapters} 章、${t.counts.sections} 節、${t.counts.tables} 個表格`; form.value?.reset(); await load() }
  catch (e: any) { msg.value = e.message }
}
function pickSource(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0]
  if (f && !cname.value) cname.value = f.name.replace(/\.(pdf|docx)$/i, '') + '（轉換範本）'
}
async function convert() {
  cmsg.value = ''; cbusy.value = true
  try {
    const t = await api('/templates/convert', { body: new FormData(cform.value) })
    const c = t.convert
    const notes = [
      `已轉成範本「${t.name}」：${t.counts.chapters} 章、${t.counts.sections} 節、${t.counts.tables} 個表格、${c.subheadings} 個小標。`,
      c.source === 'pdf' ? (c.toc ? '章節取自 PDF 目錄。' : 'PDF 沒有目錄，章節依字級與編號判斷，請檢查。') : '章節取自 Word 標題樣式或「壹、」「一、」編號。',
      c.rotated_pages?.length ? `去年第 ${c.rotated_pages.join('、')} 頁是橫式表格，無法自動辨識，已在該節的填寫說明註記。` : '',
      c.missing?.length ? `內文找不到：${c.missing.join('、')}。` : '',
      '請下載 Word 檢查後再交付使用；不合用的可以取消啟用。',
    ]
    cmsg.value = notes.filter(Boolean).join(' ')
    cform.value?.reset(); cname.value = ''
    await load(); detail.value = await api(`/templates/${t.id}`)
  } catch (e: any) { cmsg.value = e.message }
  finally { cbusy.value = false }
}
const toggle = async (t: any) => { await api(`/templates/${t.id}`, { method: 'PUT', body: { active: !t.active } }); await load() }
const show = async (t: any) => { detail.value = await api(`/templates/${t.id}`) }
load()
</script>

<template>
  <div class="space-y-4">
    <div class="card">
      <h1 class="font-bold mb-2">範本</h1>
      <table class="w-full">
        <thead><tr><th class="th">名稱</th><th class="th">類型</th><th class="th">章／節／表格</th><th class="th">匯入時間</th><th class="th">啟用</th><th class="th"></th></tr></thead>
        <tbody>
          <tr v-for="t in list" :key="t.id">
            <td class="td">{{ t.name }}</td><td class="td">{{ t.type_name }}</td>
            <td class="td">{{ t.counts.chapters }}／{{ t.counts.sections }}／{{ t.counts.tables }}</td><td class="td">{{ fmt(t.created_at) }}</td>
            <td class="td"><input type="checkbox" :checked="!!t.active" @change="toggle(t)" /></td>
            <td class="td whitespace-nowrap"><button class="btn-ghost" @click="show(t)">看結構</button>
              <a class="btn-ghost" :href="`/api/templates/${t.id}/template.docx`">下載 Word</a></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="card">
      <h2 class="font-bold mb-1">報告類型</h2>
      <p class="text-xs text-slate-500 mb-2">範本與報告都屬於一個類型，同一類型每年只能建立一本報告。停用的類型不能再匯入範本或建立報告，舊的範本與報告不受影響；還沒有範本與報告的類型可以刪除。代碼建立後不能改。</p>
      <table class="w-full">
        <thead><tr><th class="th">順序</th><th class="th">代碼</th><th class="th">名稱</th><th class="th">說明</th><th class="th">範本／報告</th><th class="th">啟用</th><th class="th"></th></tr></thead>
        <tbody>
          <tr v-for="(t, i) in types" :key="t.code" :class="{ 'opacity-50': !t.active }">
            <td class="td whitespace-nowrap"><button class="btn-ghost" :disabled="i === 0" @click="moveType(i, -1)">↑</button><button class="btn-ghost" :disabled="i === types.length - 1" @click="moveType(i, 1)">↓</button></td>
            <td class="td font-mono text-xs">{{ t.code }}</td>
            <td class="td"><input v-model="t.name" class="input" /></td>
            <td class="td"><input v-model="t.description" class="input" placeholder="（選填）" /></td>
            <td class="td">{{ t.templates }}／{{ t.reports }}</td>
            <td class="td"><input type="checkbox" :checked="!!t.active" @change="toggleType(t)" /></td>
            <td class="td whitespace-nowrap"><button class="btn-ghost" @click="saveType(t)">儲存</button>
              <button v-if="!t.templates && !t.reports" class="btn-ghost text-red-600" @click="delType(t)">刪除</button></td>
          </tr>
        </tbody>
      </table>
      <form class="grid grid-cols-4 gap-2 items-end mt-3" @submit.prevent="addType">
        <label class="text-xs">代碼（英文小寫）<input v-model="newType.code" class="input" placeholder="board_report" pattern="[a-z][a-z0-9_]{1,29}" required /></label>
        <label class="text-xs">名稱<input v-model="newType.name" class="input" placeholder="董事會年度報告" required /></label>
        <label class="text-xs">說明<input v-model="newType.description" class="input" placeholder="（選填）" /></label>
        <button class="btn">新增類型</button>
      </form>
      <p v-if="tmsg" class="text-sm text-slate-600 mt-2">{{ tmsg }}</p>
    </div>
    <form ref="form" class="card grid grid-cols-4 gap-2 items-end" @submit.prevent="upload">
      <h2 class="font-bold col-span-4">匯入範本</h2>
      <p class="col-span-4 text-xs text-slate-500">Word 範本：章用「標題 1」、節用「標題 2」、小節用「標題 3／4」。章節對照清單 xlsx（選填）提供代碼、建議負責部門與填寫說明。</p>
      <label class="text-xs">名稱<input name="name" class="input" required /></label>
      <label class="text-xs">類型<select name="report_type" class="input"><option v-for="t in activeTypes()" :key="t.code" :value="t.code">{{ t.name }}</option></select></label>
      <label class="text-xs">Word 範本 (.docx)<input name="docx" type="file" accept=".docx" class="input" required /></label>
      <label class="text-xs">章節對照清單 (.xlsx)<input name="xlsx" type="file" accept=".xlsx" class="input" /></label>
      <button class="btn">匯入</button>
      <p v-if="msg" class="col-span-3 text-sm text-slate-600">{{ msg }}</p>
    </form>
    <form ref="cform" class="card grid grid-cols-4 gap-2 items-end" @submit.prevent="convert">
      <h2 class="font-bold col-span-4">由去年年報產生範本</h2>
      <p class="col-span-4 text-xs text-slate-500">上傳去年已完成的年報（PDF 或 Word），系統會讀出章、節、（一）／1. 小標與表格表頭，套用標準版型轉成範本並匯入。
        只保留架構，不複製去年的內文與數字；每節會註明「參考去年年報第 N 頁」。掃描成圖片的 PDF 無法辨識。</p>
      <label class="text-xs">名稱<input name="name" v-model="cname" class="input" required /></label>
      <label class="text-xs">類型<select name="report_type" class="input"><option v-for="t in activeTypes()" :key="t.code" :value="t.code">{{ t.name }}</option></select></label>
      <label class="text-xs">年報 (.pdf / .docx)<input name="file" type="file" accept=".pdf,.docx" class="input" required @change="pickSource" /></label>
      <button class="btn" :disabled="cbusy">{{ cbusy ? '轉換中…' : '轉成範本' }}</button>
      <p v-if="cmsg" class="col-span-4 text-sm text-slate-600">{{ cmsg }}</p>
    </form>
    <div v-if="detail" class="card">
      <h2 class="font-bold mb-2">{{ detail.name }}</h2>
      <div v-for="c in detail.chapters" :key="c.code" class="mb-2">
        <p class="font-medium">{{ c.title }}</p>
        <ul class="text-sm pl-4"><li v-for="s in c.sections" :key="s.code"><span class="text-slate-400">{{ s.code }}</span> {{ s.title }} <span class="text-xs text-slate-500">— {{ s.dept }}</span></li></ul>
      </div>
    </div>
  </div>
</template>
