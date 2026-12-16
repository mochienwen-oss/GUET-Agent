import { readonly, shallowRef, watch } from 'vue'
import { campusEpoch, campusScope } from './runtime'

const avatar = shallowRef<string>()
export const desktopAvatar = readonly(avatar)
let revision=0

export function removeDesktopAvatar() { revision++; avatar.value=undefined }
watch(campusEpoch, removeDesktopAvatar, {flush:'sync'})

export async function setDesktopAvatar(file:File) {
  if(campusScope.value!=='school'||!['image/png','image/jpeg'].includes(file.type)||!file.size||file.size>4_000_000) {
    throw new Error('invalid_local_avatar')
  }
  // File contents stay in this renderer. Re-encoding discards source metadata,
  // rejects SVGs and never exposes a path or transfers the image to our server.
  const ticket=++revision
  const header=new Uint8Array(await file.slice(0,8).arrayBuffer())
  const valid=file.type==='image/jpeg' ? header[0]===0xff&&header[1]===0xd8&&header[2]===0xff
    : [137,80,78,71,13,10,26,10].every((value,i)=>header[i]===value)
  if(!valid)throw new Error('invalid_local_avatar')
  const picture=await createImageBitmap(file)
  try {
    if(ticket!==revision||campusScope.value!=='school')return false
    if(picture.width>6000||picture.height>6000||!picture.width||!picture.height)throw new Error('invalid_local_avatar')
    const dim=Math.min(picture.width,picture.height)
    const canvas=document.createElement('canvas')
    canvas.width=160;canvas.height=160
    const ctx=canvas.getContext('2d')
    if(!ctx)throw new Error('invalid_local_avatar')
    ctx.drawImage(picture,(picture.width-dim)/2,(picture.height-dim)/2,dim,dim,0,0,160,160)
    avatar.value=canvas.toDataURL('image/png')
    return true
  } finally {picture.close()}
}
