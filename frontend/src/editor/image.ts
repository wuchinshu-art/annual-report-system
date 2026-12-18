import { Node, mergeAttributes } from '@tiptap/core'

// 只接受本系統上傳到某一節的圖片；貼上的外部網址圖片一律不收（匯出時拿不到，也可能洩漏瀏覽紀錄）
export const OWN_IMAGE = /^\/api\/sections\/\d+\/images\/[0-9a-f]{64}$/
export const IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/gif']

export const SectionImage = Node.create({
  name: 'image',
  group: 'block',
  atom: true,
  draggable: true,
  addAttributes: () => ({ src: { default: null }, alt: { default: null }, title: { default: null } }),
  parseHTML: () => [{ tag: 'img[src]', getAttrs: el => OWN_IMAGE.test((el as HTMLElement).getAttribute('src') ?? '') ? null : false }],
  renderHTML: ({ HTMLAttributes }) => ['img', mergeAttributes(HTMLAttributes, { class: 'section-image' })],
})
