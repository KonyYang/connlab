import type { GalleryPhoto, PhotoGroup, PhotoPlan } from '../../api/sampleGallery';

export type Position = {group: number; index: number};
export type Destination = {group: number; index?: number};

export function firstFigure(plan: PhotoPlan, group: number) {
  return (plan.start ?? 1) + plan.groups.slice(0, group).reduce((n,g) => n + g.photos.length, 0);
}

export function photoRows(count: number, layout: PhotoGroup['layout']) {
  const rows: number[] = [];
  if (count > 0 && (layout === 'first' || (layout === 'auto' && count % 2))) rows.push(1);
  for (let remaining = count - rows.length; remaining > 0;) {
    const width = layout === 'single' ? 1 : Math.min(remaining, 2);
    rows.push(width);
    remaining -= width;
  }
  return rows;
}

export function placePhotos(plan: PhotoPlan, target: Destination, photos: GalleryPhoto[]): PhotoPlan {
  const groups = plan.groups.slice();
  const {group, index} = target;
  if (groups[group]?.locked || !photos.length) return plan;
  const original = groups[group] ?? {caption:'', layout:'auto', photos:[]};
  const items = original.photos.slice();
  if (index === undefined) {
    items.push(...photos);
  } else {
    const {slot_id, replaced_slot_id, caption, sample_rows, row_ids, links_changed} = items[index];
    items[index] = {...photos[0], replaced_slot_id:replaced_slot_id ?? slot_id, caption, sample_rows, row_ids, links_changed};
  }
  groups[group] = {...original, photos:items};
  return {...plan, groups};
}

export function editPhoto(plan: PhotoPlan, at: Position, edits: Partial<GalleryPhoto>): PhotoPlan {
  const groups = plan.groups.slice();
  const group = groups[at.group];
  const photos = group.photos.slice();
  photos[at.index] = {...photos[at.index],...edits};
  groups[at.group] = {...group, photos};
  return {...plan, groups};
}

export function splitGroup(plan: PhotoPlan, at: Position): PhotoPlan {
  const groups = plan.groups.slice();
  const original = groups[at.group];
  if (original.locked || at.index <= 0 || at.index >= original.photos.length) return plan;
  groups.splice(at.group, 1,
    {...original, photos:original.photos.slice(0,at.index)},
    {layout:'auto',caption:'',photos:original.photos.slice(at.index)});
  return {...plan, groups};
}

function combinedCaption(first: PhotoGroup, second: PhotoGroup) {
  return [...new Set([first.caption,second.caption].filter(Boolean))].join(' / ');
}

export function mergePrevious(plan: PhotoPlan, index: number): PhotoPlan {
  const groups = plan.groups.slice();
  const [first, second] = [groups[index-1],groups[index]];
  if (!first || first.locked || second.locked) return plan;
  const caption = combinedCaption(first,second);
  groups.splice(index-1,2,{layout:'auto', caption, photos:[...first.photos,...second.photos]});
  return {...plan, groups};
}

export function movePhoto(plan: PhotoPlan, from: Position, to?: Position): PhotoPlan {
  if (plan.groups[from.group].locked || (to && plan.groups[to.group].locked)) return plan;
  const groups = plan.groups.map(group => ({...group, photos: group.photos.slice()}));
  const [photo] = groups[from.group].photos.splice(from.index,1);
  if (to) groups[to.group].photos.splice(to.index,0,photo);
  if (!groups[from.group].photos.length) {
    // Moving the last photo merges two groups. Keep both authors' captions.
    if (to) {
      const first = groups[Math.min(from.group,to.group)];
      const second = groups[Math.max(from.group,to.group)];
      groups[to.group].caption = combinedCaption(first,second);
    }
    groups.splice(from.group,1);
  }
  return {...plan, groups};
}

export function neighbor(plan: PhotoPlan, at: Position, step: 1 | -1): Position | undefined {
  const current = plan.groups[at.group];
  const index = at.index + step;
  if (index >= 0 && index < current.photos.length) return {group:at.group,index};
  const group = at.group + step;
  const next = plan.groups[group];
  if (next && !next.locked) return {group,index:step < 0 ? next.photos.length : 0};
}
