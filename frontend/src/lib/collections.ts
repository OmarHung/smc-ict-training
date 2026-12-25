/** 勾選或取消一個項目；回傳新的陣列，不改動原本的。 */
export function toggleItem<Item>(items: readonly Item[], item: Item): Item[] {
  return items.includes(item) ? items.filter((existing) => existing !== item) : [...items, item];
}

/** 把一個成員加入集合，已經在裡面就移除（例如展開 / 收合一列）；回傳新的集合，不改動原本的。 */
export function toggleMember<Member>(members: ReadonlySet<Member>, member: Member): Set<Member> {
  const next = new Set(members);
  if (!next.delete(member)) {
    next.add(member);
  }
  return next;
}

/** 把新的紀錄放到清單最前面；清單裡已經有的同一筆（相同 `id`）以新的內容為準。 */
export function prependById<Item extends { id: string }>(
  current: readonly Item[] | undefined,
  created: readonly Item[],
): Item[] {
  const createdIds = new Set(created.map((item) => item.id));
  const remaining = (current ?? []).filter((item) => !createdIds.has(item.id));
  return [...created, ...remaining];
}

/** 用新的內容換掉清單裡同一筆（相同 `id`）紀錄，順序不變；還沒有清單時維持沒有。 */
export function replaceById<Item extends { id: string }>(
  current: readonly Item[] | undefined,
  updated: Item,
): Item[] | undefined {
  return current?.map((item) => (item.id === updated.id ? updated : item));
}
