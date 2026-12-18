<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { EditorContent, useEditor } from '@tiptap/vue-3'
import StarterKit from '@tiptap/starter-kit'
import Paragraph from '@tiptap/extension-paragraph'
import Underline from '@tiptap/extension-underline'
import TextAlign from '@tiptap/extension-text-align'
import Table from '@tiptap/extension-table'
import TableRow from '@tiptap/extension-table-row'
import TableCell from '@tiptap/extension-table-cell'
import TableHeader from '@tiptap/extension-table-header'
import { ApiError, api, fmt } from '../api'
import { router } from '../router'
import Badge from '../components/Badge.vue'
import { IMAGE_TYPES, SectionImage } from '../editor/image'

const props = defineProps<{ id: string }>()
const sec = ref<any>(null), versions = ref<any[]>([]), approvals = ref<any[]>([]), users = ref<any[]>([])
const msg = ref(''), dirty = ref(false), note = ref(''), extraTo = ref(''), route = ref<{ steps: { account: string; name: string }[]; error: string | null } | null>(null)
// 範本的「填寫說明」「表格標題」段落樣式，匯出 Word 時對應同名樣式
const StyledParagraph = Paragraph.extend({
  addAttributes: () => ({ style: { default: null, parseHTML: el => el.getAttribute('data-style'), renderHTML: a => a.style ? { 'data-style': a.style } : {} } }),
})
const editor = useEditor({
  extensions: [StarterKit.configure({ paragraph: false, heading: { levels: [2, 3, 4] } }), StyledParagraph, Underline,
    TextAlign.configure({ types: ['heading', 'paragraph'] }), Table.configure({ resizable: false }), TableRow, TableHeader, TableCell, SectionImage],
  onUpdate: () => { dirty.value = true },
  editorProps: {
    // 貼上或拖進圖片檔：先上傳到這一節，再插入
    handlePaste: (_view, e) => insertImages(Array.from(e.clipboardData?.files ?? [])),
    handleDrop: (view, e, _slice, moved) => !moved && insertImages(Array.from((e as DragEvent).dataTransfer?.files ?? []),
      view.posAtCoords({ left: (e as DragEvent).clientX, top: (e as DragEvent).clientY })?.pos),
  },
})
// 可以編輯 = 有權限，而且沒有別人持有編輯鎖
const editable = computed(() => !!sec.value?.can.edit && (!sec.value.lock || sec.value.lock.mine))
// 上傳 Word 的節：內容只能用上傳的方式更新，編輯器只顯示文字預覽
const isUpload = computed(() => sec.value?.kind === 'upload')
const typing = computed(() => editable.value && !isUpload.value)
async function lock() {
  try { sec.value.lock = (await api(`/sections/${props.id}/lock`, { method: 'POST' })).lock }
  catch (e: any) { if (e instanceof ApiError && e.status === 423) await refreshMeta(); else throw e }
  editor.value?.setEditable(typing.value)
}
async function refreshMeta() { Object.assign(sec.value, await api(`/sections/${props.id}?meta_only=true`)) }
async function load() {
  try { sec.value = await api(`/sections/${props.id}`) }
  catch (e: any) { if (e instanceof ApiError && e.status === 404) { router.push('/inbox'); return } throw e }
  editor.value?.commands.setContent(sec.value.content, false)
  if (sec.value.can.edit && !sec.value.lock) await lock()
  editor.value?.setEditable(typing.value)
  ;[versions.value, approvals.value, files.value] = await Promise.all([api(`/sections/${props.id}/versions`), api(`/sections/${props.id}/approvals`),
    api(`/sections/${props.id}/attachments`)])
  if (sec.value.can.approve && !users.value.length) users.value = await api('/users')
  route.value = sec.value.can.submit ? await api(`/sections/${props.id}/route`) : null
  dirty.value = false
  if (!cmpB.value) { cmpB.value = sec.value.current_ver; cmpA.value = Math.max(1, sec.value.current_ver - 1) }
}
async function act(path: string, body: any = {}, ok = '') {
  msg.value = ''
  try {
    if (path === 'submit' && dirty.value) await save()
    await api(`/sections/${props.id}/${path}`, { body: { comment: note.value || null, ...body } })
    note.value = ''; extraTo.value = ''
    msg.value = ok
    await load()
  } catch (e: any) { msg.value = e.message }
}
async function forceUnlock() {
  if (!confirm(`${sec.value.lock.name} 正在編輯，強制解除會讓他尚未儲存的修改無法存檔。確定？`)) return
  try { await api(`/sections/${props.id}/lock`, { method: 'DELETE' }); await load() } catch (e: any) { msg.value = e.message }
}
const ACTION: Record<string, string> = { approve: '核可', return: '退回' }
const APPROVAL: Record<string, string> = { pending: '簽核中', approved: '已核可', returned: '已退回', cancelled: '已抽回' }
// 版本比較
const cmpA = ref(0), cmpB = ref(0), cmp = ref<any>(null), onlyChanges = ref(true)
async function compare(a = cmpA.value, b = cmpB.value) {
  if (a > b) [a, b] = [b, a]
  cmpA.value = a; cmpB.value = b
  try { cmp.value = await api(`/sections/${props.id}/diff?a=${a}&b=${b}`) } catch (e: any) { msg.value = e.message }
}
async function comparePrev() {
  try { cmp.value = await api(`/sections/${props.id}/diff-prev`) } catch (e: any) { msg.value = e.message }
}
// 只看差異時，連續相同的段只留前後各一段
const shown = computed(() => {
  const ls = cmp.value?.lines ?? []
  if (!onlyChanges.value) return ls
  const keep = ls.map((l: any, i: number) => l.op !== 'equal' || ls[i - 1]?.op && ls[i - 1].op !== 'equal' || ls[i + 1]?.op && ls[i + 1].op !== 'equal')
  const out: any[] = []
  ls.forEach((l: any, i: number) => { if (keep[i]) out.push(l); else if (out.at(-1)?.op !== 'skip') out.push({ op: 'skip' }) })
  return out
})
const KIND: Record<string, string> = { img: 'text-xs italic', h2: 'font-bold', h3: 'font-bold', h4: 'font-semibold', row: 'font-mono text-xs', table: 'text-xs text-slate-400', li: 'pl-4' }
const verNote = (ver: number) => approvals.value.filter(a => a.ver === ver).map(a => APPROVAL[a.status]).join('、')
async function save(milestone = 'manual') {
  msg.value = ''
  try {
    const r = await api(`/sections/${props.id}/content`, { method: 'PUT', body: { base_ver: sec.value.current_ver, content: editor.value!.getJSON(), milestone } })
    msg.value = r.changed ? `已存成 v${r.ver}` : '內容沒有變更'
    await load()
  } catch (e: any) { msg.value = e.message; if (e instanceof ApiError && e.status === 423) { await refreshMeta(); editor.value?.setEditable(typing.value) } }
}
// 版本還原：舊版內容存成新的一版；有未存的修改先存成一版，不會遺失
const MILESTONE: Record<string, string> = { template: '範本', manual: '手動', auto: '自動', restore: '還原', carry: '去年內容' }
async function restore(ver: number) {
  if (!confirm(`把 v${ver} 的內容存成新的一版（v${sec.value.current_ver + 1}${dirty.value ? ' 之後' : ''}）？\n目前的版本仍保留在版本清單，之後可以再還原回來。`)) return
  if (dirty.value) { await save(); if (dirty.value) return }
  msg.value = ''
  try {
    const r = await api(`/sections/${props.id}/restore`, { body: { ver, base_ver: sec.value.current_ver } })
    msg.value = r.changed ? `已還原 v${ver}，存成 v${r.ver}` : `v${ver} 與目前內容相同，沒有產生新版本`
    cmp.value = null
    await load()
  } catch (e: any) { msg.value = e.message; if (e instanceof ApiError && e.status === 423) { await refreshMeta(); editor.value?.setEditable(typing.value) } }
}
const fileInput = ref<HTMLInputElement | null>(null), uploading = ref(false)
const size = (n: number) => n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.ceil(n / 1024)} KB`
const fileUrl = (ver?: number) => `/api/sections/${props.id}/file${ver ? `?ver=${ver}` : ''}`
async function upload() {
  const f = fileInput.value?.files?.[0]
  if (!f) return
  const body = new FormData()
  body.append('file', f); body.append('base_ver', String(sec.value.current_ver))
  msg.value = ''; uploading.value = true
  try {
    const r = await api(`/sections/${props.id}/upload`, { body })
    msg.value = r.changed ? `已上傳，存成 v${r.ver}` : '和目前的檔案相同，沒有產生新版本'
    fileInput.value!.value = ''
    await load()
  } catch (e: any) { msg.value = e.message; if (e instanceof ApiError && e.status === 423) { await refreshMeta(); editor.value?.setEditable(typing.value) } }
  finally { uploading.value = false }
}
// 內文圖片
const imageInput = ref<HTMLInputElement | null>(null)
function insertImages(files: File[], pos?: number) {
  const imgs = files.filter(f => IMAGE_TYPES.includes(f.type))
  if (!imgs.length || !typing.value) return false
  ;(async () => {
    for (const f of imgs) {
      const body = new FormData()
      body.append('file', f)
      try {
        const r = await api(`/sections/${props.id}/images`, { body })
        const node = { type: 'image', attrs: { src: r.src, alt: r.name } }
        pos === undefined ? editor.value!.chain().focus().insertContent(node).run() : editor.value!.chain().focus().insertContentAt(pos, node).run()
      } catch (e: any) { msg.value = `${f.name}：${e.message}` }
    }
  })()
  return true
}
function pickImage() {
  const fs = Array.from(imageInput.value?.files ?? [])
  if (fs.some(f => !IMAGE_TYPES.includes(f.type))) msg.value = '只接受 PNG、JPEG、GIF 圖片'
  insertImages(fs)
  imageInput.value!.value = ''
}
// 參考附件（不匯出）
const files = ref<any[]>([]), attachInput = ref<HTMLInputElement | null>(null), attaching = ref(false)
async function loadFiles() { files.value = await api(`/sections/${props.id}/attachments`) }
async function attach() {
  const fs = Array.from(attachInput.value?.files ?? [])
  if (!fs.length) return
  attaching.value = true; msg.value = ''
  try {
    for (const f of fs) {
      const body = new FormData()
      body.append('file', f)
      try { await api(`/sections/${props.id}/attachments`, { body }) } catch (e: any) { msg.value = `${f.name}：${e.message}` }
    }
    attachInput.value!.value = ''
    await loadFiles()
  } finally { attaching.value = false }
}
async function detach(f: any) {
  if (!confirm(`移除附件「${f.name}」？`)) return
  try { await api(`/sections/${props.id}/attachments/${f.id}`, { method: 'DELETE' }); await loadFiles() } catch (e: any) { msg.value = e.message }
}
const timer = setInterval(() => dirty.value && typing.value && save('auto'), 5 * 60_000)
// 開著編輯頁就續約編輯鎖（伺服器 15 分鐘沒續約自動失效）
const beat = setInterval(() => sec.value?.lock?.mine && lock().catch(() => {}), 4 * 60_000)
const release = () => { if (sec.value?.lock?.mine) fetch(`/api/sections/${props.id}/lock`, { method: 'DELETE', credentials: 'same-origin', keepalive: true }) }
window.addEventListener('pagehide', release)
onBeforeUnmount(() => { clearInterval(timer); clearInterval(beat); release(); window.removeEventListener('pagehide', release); editor.value?.destroy() })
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
      <div v-if="sec.lock && !sec.lock.mine" class="rounded border border-amber-300 bg-amber-50 p-2 text-sm flex items-center gap-2">
        🔒 {{ sec.lock.name }}（{{ sec.lock.by }}）正在編輯這一節（{{ fmt(sec.lock.at) }} 起），目前唯讀。
        <button class="btn-ghost ml-auto" @click="load">重新整理</button>
        <button v-if="sec.can.unlock" class="btn-danger" @click="forceUnlock">強制解除</button>
      </div>
      <div v-if="isUpload" class="card space-y-2 text-sm">
        <p class="text-slate-600">這一節上傳 Word 檔（例如會計師出具的財務報告），匯出時原樣併入年報；下方只是文字預覽，不能直接修改。</p>
        <p v-if="sec.file">目前檔案：<a :href="fileUrl()" class="text-blue-700 hover:underline">{{ sec.file.name }}</a>
          <span class="text-slate-400">（{{ size(sec.file.size) }}）</span></p>
        <p v-else class="text-slate-500">還沒有上傳檔案。</p>
        <div v-if="editable" class="flex items-center gap-2">
          <input ref="fileInput" type="file" accept=".docx,application/vnd.openxmlformats-officedocument.wordprocessingml.document" class="text-xs" />
          <button class="btn" :disabled="uploading" @click="upload">{{ uploading ? '上傳中…' : sec.file ? '上傳新版' : '上傳' }}</button>
        </div>
      </div>
      <div v-if="typing && editor" class="flex flex-wrap gap-1 text-sm">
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
        <button class="btn-ghost" title="也可以直接貼上或拖進圖片" @click="imageInput?.click()">插入圖片</button>
        <input ref="imageInput" type="file" accept="image/png,image/jpeg,image/gif" multiple class="hidden" @change="pickImage" />
        <button class="btn ml-auto" :disabled="!dirty" @click="save()">儲存</button>
      </div>
      <p v-else-if="!sec.lock && !editable" class="text-xs text-slate-500">唯讀：{{ sec.status === 'draft' ? '你不是這一節的撰稿人' : sec.status === 'submitted' ? '送審中，退回或抽回後才能修改' : sec.status === 'frozen' ? '已定版；要修改請專案經理在報告頁「開始修訂」後重新開放這一節' : '已核可，專案經理重新開放後才能修改' }}。</p>
      <div v-if="sec.can.submit || sec.can.approve || sec.can.withdraw || sec.can.reopen" class="card space-y-2">
        <p v-if="sec.approval" class="text-sm">送審 v{{ sec.approval.ver }}，目前輪到 <b>{{ sec.approval.assignee_name }}</b>
          <span v-if="sec.approval.proxy_for" class="text-amber-700">（你代理 {{ sec.approval.proxy_for }} 簽核）</span></p>
        <textarea v-model="note" class="input" rows="2" :placeholder="sec.can.approve ? '簽核意見（退回時必填）' : '說明（選填）'"></textarea>
        <div class="flex flex-wrap items-center gap-2">
          <button v-if="sec.can.submit" class="btn" :disabled="!!route?.error" @click="act('submit', {}, '已送審')">送審</button>
          <template v-if="sec.can.approve">
            <button class="btn" @click="act('approve', {}, '已核可')">核可</button>
            <button class="btn-danger" @click="act('return', {}, '已退回撰稿人')">退回</button>
            <select v-model="extraTo" class="input w-48"><option value="">加簽給…</option>
              <option v-for="x in users" :key="x.account" :value="x.account">{{ x.name }}（{{ x.account }}）</option></select>
            <button class="btn-ghost" :disabled="!extraTo" @click="act('extra', { account: extraTo }, '已加簽')">加簽</button>
          </template>
          <button v-if="sec.can.withdraw" class="btn-ghost" @click="act('withdraw', {}, '已抽回')">抽回</button>
          <button v-if="sec.can.reopen" class="btn-ghost" @click="act('reopen', {}, '已重新開放修改')">重新開放修改</button>
        </div>
        <p v-if="route" class="text-xs" :class="route.error ? 'text-red-600' : 'text-slate-500'">
          <template v-if="route.error">無法送審：{{ route.error }}</template>
          <template v-else>送審後依序由 {{ route.steps.map(s => s.name).join(' → ') }} 簽核；送審中不能修改，直到核可後重新開放、被退回或抽回。</template></p>
      </div>
      <p v-if="msg" class="text-sm text-slate-600">{{ msg }}</p>
      <div v-if="cmp" class="card space-y-2">
        <div class="flex flex-wrap items-center gap-2 text-sm">
          <b>版本比較</b>
          <span>{{ cmp.a.label ?? `v${cmp.a.ver}` }}（{{ cmp.a.created_by }}，{{ fmt(cmp.a.created_at) }}）→ v{{ cmp.b.ver }}（{{ cmp.b.created_by }}，{{ fmt(cmp.b.created_at) }}）</span>
          <span class="text-xs"><span class="text-green-700">新增 {{ cmp.stats.insert }}</span>・<span class="text-red-700">刪除 {{ cmp.stats.delete }}</span>・<span class="text-amber-700">修改 {{ cmp.stats.change }}</span> 段</span>
          <label class="text-xs ml-auto"><input v-model="onlyChanges" type="checkbox" /> 只看差異</label>
          <button v-if="editable && cmp.a.ver && cmp.b.ver === sec.current_ver && cmp.a.ver !== sec.current_ver" class="btn-ghost" @click="restore(cmp.a.ver)">還原成 v{{ cmp.a.ver }}</button>
          <button class="btn-ghost" @click="cmp = null">關閉</button>
        </div>
        <p v-if="!cmp.stats.insert && !cmp.stats.delete && !cmp.stats.change" class="text-sm text-slate-500">兩個版本的文字相同（可能只有格式不同）。</p>
        <div class="text-sm space-y-0.5 max-h-[60vh] overflow-auto">
          <template v-for="(l, i) in shown" :key="i">
            <p v-if="l.op === 'skip'" class="text-xs text-slate-400 text-center">⋯ 未變更 ⋯</p>
            <p v-else class="rounded px-2 py-0.5 whitespace-pre-wrap" :class="[KIND[l.kind],
              { equal: 'text-slate-500', insert: 'bg-green-50 text-green-800', delete: 'bg-red-50 text-red-700 line-through', change: 'bg-amber-50' }[l.op as string]]">
              <span class="select-none text-slate-400 mr-1">{{ { insert: '＋', delete: '－', change: '～', equal: '　' }[l.op as string] }}</span>
              <template v-if="l.op === 'change'"><span v-for="(g, j) in l.segs" :key="j"
                :class="{ insert: 'bg-green-200 text-green-900', delete: 'bg-red-200 text-red-800 line-through', equal: '' }[g.op as string]">{{ g.text }}</span></template>
              <template v-else>{{ l.text }}</template>
            </p>
          </template>
        </div>
      </div>
      <div class="card"><EditorContent :editor="editor" /></div>
    </div>
    <aside class="space-y-4">
      <div class="card h-fit">
        <h2 class="font-bold text-sm mb-2">版本（目前 v{{ sec.current_ver }}<template v-if="sec.approved_ver">・核可 v{{ sec.approved_ver }}</template>）</h2>
        <div v-if="versions.length > 1" class="flex items-center gap-1 text-xs mb-2">
          <select v-model.number="cmpA" class="input py-0.5"><option v-for="v in versions" :key="v.ver" :value="v.ver">v{{ v.ver }}</option></select>→
          <select v-model.number="cmpB" class="input py-0.5"><option v-for="v in versions" :key="v.ver" :value="v.ver">v{{ v.ver }}</option></select>
          <button class="btn-ghost py-0.5 px-2" :disabled="cmpA === cmpB" @click="compare()">比較</button>
        </div>
        <button v-if="sec.prev_section_id" class="btn-ghost text-xs mb-2 w-full" @click="comparePrev">與去年定版比較</button>
        <button v-if="sec.approved_ver && sec.approved_ver !== sec.current_ver" class="btn-ghost text-xs mb-2 w-full" @click="compare(sec.approved_ver, sec.current_ver)">與核可版 v{{ sec.approved_ver }} 比較</button>
        <ul class="text-xs space-y-1">
          <li v-for="v in versions" :key="v.ver">
            <span v-if="v.ver !== sec.current_ver" class="float-right space-x-2">
              <button class="text-blue-700 hover:underline" @click="compare(v.ver, sec.current_ver)">與目前比較</button>
              <button v-if="editable" class="text-blue-700 hover:underline" @click="restore(v.ver)">還原</button></span>
            v{{ v.ver }}・{{ MILESTONE[v.milestone as string] ?? v.milestone }}<template v-if="v.restored_from">自 v{{ v.restored_from }}</template>・{{ v.created_by }}
            <template v-if="v.file_name"><br /><a :href="fileUrl(v.ver)" class="text-blue-700 hover:underline">📄 {{ v.file_name }}</a></template>
            <span v-if="verNote(v.ver)" class="text-amber-700">・{{ verNote(v.ver) }}</span><br /><span class="text-slate-400">{{ fmt(v.created_at) }}</span></li>
        </ul>
      </div>
      <div class="card h-fit">
        <h2 class="font-bold text-sm mb-1">附件</h2>
        <p class="text-xs text-slate-400 mb-2">佐證、參考資料，不會匯出到年報。</p>
        <ul v-if="files.length" class="text-xs space-y-1 mb-2">
          <li v-for="f in files" :key="f.id">
            <button v-if="f.can_remove" class="float-right text-red-600 hover:underline" @click="detach(f)">移除</button>
            <a :href="`/api/sections/${props.id}/attachments/${f.id}`" class="text-blue-700 hover:underline break-all">📎 {{ f.name }}</a>
            <br /><span class="text-slate-400">{{ size(f.size) }}・{{ f.created_by_name ?? f.created_by }}・{{ fmt(f.created_at) }}</span></li>
        </ul>
        <p v-else class="text-xs text-slate-500 mb-2">沒有附件。</p>
        <div v-if="sec.can.attach" class="space-y-1">
          <input ref="attachInput" type="file" multiple class="text-xs w-full"
            accept=".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.odt,.ods,.csv,.txt,.png,.jpg,.jpeg,.gif" />
          <button class="btn-ghost text-xs w-full" :disabled="attaching" @click="attach">{{ attaching ? '上傳中…' : '上傳附件' }}</button>
        </div>
      </div>
      <div v-if="approvals.length" class="card h-fit">
        <h2 class="font-bold text-sm mb-2">簽核紀錄</h2>
        <div v-for="a in approvals" :key="a.id" class="text-xs mb-3">
          <p class="font-medium">v{{ a.ver }} {{ APPROVAL[a.status] }}・{{ a.started_by_name }} 送審 {{ fmt(a.started_at) }}</p>
          <p v-if="a.note" class="text-slate-500">「{{ a.note }}」</p>
          <ul class="ml-2 border-l pl-2 space-y-0.5">
            <li v-for="st in a.steps" :key="st.seq" :class="a.status === 'pending' && st.seq === a.cur_seq ? 'text-amber-700 font-medium' : ''">
              {{ st.assignee_name ?? st.assignee }}<span v-if="st.kind === 'extra'">（加簽）</span>：
              <template v-if="st.action">{{ ACTION[st.action] }}<span v-if="st.proxy_for">（{{ st.acted_by_name }} 代理）</span> {{ fmt(st.acted_at) }}
                <span v-if="st.comment" class="block text-slate-500">「{{ st.comment }}」</span></template>
              <template v-else-if="a.status === 'pending' && st.seq === a.cur_seq">待簽</template>
              <template v-else-if="a.status === 'pending'">未到</template>
              <template v-else>—</template>
            </li>
          </ul>
        </div>
      </div>
    </aside>
  </div>
</template>
