<template>
  <div class="campus-result">
    <!-- 校园空教室查询结果：作为一条消息展示。数字是主角（橙色数据色），
         楼栋用刻度条表现占比，教室号是可复制的 chip。 -->
    <div class="campus-result-top">
      <span class="campus-result-total tabular">{{ result.summary.total }}</span>
      <span class="campus-result-cap">
        {{ $t('chat.campus.roomsFree') }}
        <span v-if="result.date" class="campus-result-date">{{ result.date }}<template v-if="result.query?.end_date && result.query.end_date !== result.date"> {{ $t('chat.campus.dateRange', { end: result.query.end_date }) }}</template></span>
      </span>
    </div>
    <p v-if="result.query" class="campus-result-date campus-result-query">
      <span v-if="result.query.weekdays?.length">{{ $t('chat.campus.weekdayPrefix') }}{{ result.query.weekdays.join($t('chat.campus.listSep')) }} · </span>
      <span v-if="result.query.building">{{ result.query.building }} · </span>
      <span v-if="result.query.room">{{ result.query.room }} · </span>
      <span v-if="result.query.room_type">{{ result.query.room_type }} · </span>
      <span v-if="result.query.seats != null">{{ $t('chat.campus.seatMin', { n: result.query.seats }) }} · </span>
      {{ campusUnits(result.units) }}
    </p>
    <div class="campus-result-groups">
      <div v-for="group in result.summary.buildings" :key="group.name" class="campus-result-group">
        <div class="campus-result-group-head">
          <p class="campus-result-group-name">{{ group.name }}</p>
          <span class="campus-result-count tabular">{{ group.rooms.length }}</span>
        </div>
        <span class="campus-result-bar" aria-hidden="true"><i :style="{ width: barWidth(group.rooms.length) }" /></span>
        <div class="campus-result-chips">
          <span v-for="room in group.rooms" :key="room.code" class="campus-result-chip"
            :title="$t('chat.campus.roomTitle', { type: room.type, seats: room.seats }) + (room.remark ? ' · ' + room.remark : '')">
            {{ room.code || room.name }}
          </span>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { CampusResult } from '@/features/chat/types'
import { useI18n } from 'vue-i18n'

const props = defineProps<{ result: CampusResult }>()

const { t } = useI18n()

// 节次名走 locales：中文「第1节 / 中午 / 第5节」，英文 Period n / Noon
function campusUnits(units: string[]) {
  const label = (unit: string) => {
    const index = Number(unit)
    if (!Number.isFinite(index)) return unit
    return index === 5 ? t('chat.campus.unitNoon') : t('chat.campus.unitPeriod', { n: index <= 4 ? index : index - 1 })
  }
  return units.map(label).join(t('chat.campus.listSep'))
}
// 楼栋刻度条：以间数最多的楼栋为 100%，最少也留 6% 让"有但很少"看得出来
function barWidth(count: number) {
  const buildings = props.result?.summary?.buildings || []
  const max = Math.max(1, ...buildings.map(b => b.rooms.length))
  return `${Math.max(6, Math.round((count / max) * 100))}%`
}
</script>

<style scoped>
/* ── 空教室结果：橙色数据区 ──
   数字是主角（32px 等宽橙），楼栋用 2px 刻度条表达占比，教室号是 chip。
   这里的数据色是"橙色只给数据"这条规则的唯一落点。 */
.campus-result {
  margin: 14px 0 2px;
  padding: 16px 18px 6px;
  background: var(--surface);
  border: 1px solid var(--border-strong);
  border-top: 2px solid var(--data-fill);
  border-radius: 12px;
}
.campus-result-top {
  display: flex;
  align-items: flex-end;
  gap: 10px;
}
.campus-result-total {
  font-size: 32px;
  font-weight: 500;
  line-height: 0.95;
  letter-spacing: -0.03em;
  color: var(--data);
}
.campus-result-cap {
  display: flex;
  flex-direction: column;
  gap: 3px;
  padding-bottom: 2px;
  font-size: 12px;
  color: var(--text-muted);
}
.campus-result-date {
  font-size: 11px;
  color: var(--text-faint);
  font-variant-numeric: tabular-nums;
}
.campus-result-query {
  margin: 12px 0 0;
  padding-top: 10px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  line-height: 1.65;
  color: var(--text-muted);
}
.campus-result-groups {
  margin-top: 2px;
}
.campus-result-group {
  padding: 12px 0;
  border-top: 1px solid var(--border);
}
.campus-result-group:first-child {
  border-top: none;
}
.campus-result-group-head {
  display: flex;
  align-items: baseline;
  gap: 8px;
}
.campus-result-group-name {
  flex: 1;
  min-width: 0;
  margin: 0;
  font-size: 13px;
  font-weight: 600;
  color: var(--text);
}
.campus-result-count {
  font-size: 13px;
  font-weight: 600;
  color: var(--data);
}
/* 刻度条：轨道用极淡橙，填充用橙 —— 长度即占比，比再画一组柱子轻 */
.campus-result-bar {
  display: block;
  height: 2px;
  margin: 8px 0 10px;
  border-radius: 1px;
  background: var(--data-soft);
  overflow: hidden;
}
.campus-result-bar i {
  display: block;
  height: 100%;
  border-radius: 1px;
  background: var(--data-fill);
}
.campus-result-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.campus-result-chip {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 5px;
  border: 1px solid transparent;
  background: var(--data-soft);
  font-size: 12px;
  color: var(--data);
  font-variant-numeric: tabular-nums;
  cursor: default;
}
.campus-result-chip:hover {
  border-color: var(--data-fill);
}
</style>
