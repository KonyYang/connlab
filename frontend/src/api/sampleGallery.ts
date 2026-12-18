import type { SampleRowLink } from './reportAuthoring';

export type GallerySample = SampleRowLink & {
  id: string;
  originalRow?: number;
  description?: string;
};

export type GalleryPhoto = {
  slot_id?: string;
  source_id?: string;
  // Source identity for an existing Word slot, never an insertion request.
  linked_source_id?: string;
  file?: File;
  missing_file?: string;
  replaced_slot_id?: string;
  caption: string;
  sample_rows?: SampleRowLink[];
  links_changed?: boolean;
  rotation?: number;
  // Increment since the last Word read. Never resend the stored DrawingML transform.
  rotation_degrees?: 0 | 90 | 180 | 270;
  flip_horizontal?: boolean;
  flip_vertical?: boolean;
  preview_unavailable?: boolean;
  // Remember the selected grid identities, even while the user is changing row order.
  row_ids?: string[];
};

export type PhotoGroup = {
  layout: 'auto' | 'single' | 'pairs' | 'triples' | 'first';
  caption: string;
  photos: GalleryPhoto[];
  locked?: boolean;
};

export type PhotoPlan = {
  groups: PhotoGroup[];
  start?: number;
  caption_ids?: string[];
};

export function figureLabel(start: number, count: number) {
  if (count < 1) return '';
  if (count === 1) return 'Figure ' + start;
  return 'Figures ' + start + (count === 2 ? '&' : '~') + (start + count - 1);
}

export function galleryLinks(photo: GalleryPhoto, samples: GallerySample[]) {
  const links = photo.row_ids
    ? photo.row_ids.map(id => samples.find(sample => sample.id === id))
    : (photo.sample_rows ?? []).map(link => samples.find(sample => sample.originalRow === link.row));
  return {
    selected: links.filter((link): link is GallerySample => !!link),
    stale: !!photo.links_changed || links.some(link => !link),
  };
}

function mapPhotos(plan: PhotoPlan, transform: (photo: GalleryPhoto, number: number) => GalleryPhoto): PhotoPlan {
  let number = plan.start ?? 1;
  return {...plan, groups: plan.groups.map(group => ({
    ...group, photos: group.photos.map(photo => transform(photo, number++)),
  }))};
}

export function alignPhotoPlan(plan: PhotoPlan, samples: GallerySample[]) {
  return mapPhotos(plan, (photo, number) => {
    const {selected, stale} = galleryLinks(photo, samples);
    if (stale) throw new Error('Check the sample links for Figure ' + number + ' before saving.');
    return {...photo, sample_rows:selected.map(({row, part}) => ({row, part}))};
  });
}

export function pendingPhotoPlan(plan: PhotoPlan) {
  return mapPhotos(plan, ({file, ...item}) => file ? {...item, missing_file:file.name} : item);
}

// An explicit empty plan removes all photos. Omit photo_plan for unrelated edits.
export function appendPhotoPlan(body: FormData, plan: PhotoPlan) {
  const empty = plan.groups.findIndex(group => !group.photos.length && group.caption.trim());
  if (empty !== -1) throw new Error('Add photos to group ' + (empty+1) + ' or remove its empty caption.');
  if (plan.groups.some(group => group.caption.length > 2000)) {
    throw new Error('Shorten each caption to 2,000 characters before saving.');
  }
  let index = 0;
  return {groups: plan.groups.filter(group => group.photos.length).map(({layout, caption, photos}) => ({
    layout, caption,
    photos: photos.map(photo => {
      if (photo.missing_file) throw new Error('Choose ' + photo.missing_file + ' again or remove the photo.');
      const {slot_id, source_id, replaced_slot_id, sample_rows, file} = photo;
      if ([slot_id, source_id, file].filter(Boolean).length !== 1) {
        throw new Error('Select a file or project image for each photo.');
      }
      if (file) body.append('files', file);
      return {
        slot_id, source_id, file_index:file ? index++ : undefined, replaced_slot_id,
        caption:photo.caption, rotation_degrees:photo.rotation_degrees || undefined,
        sample_rows:sample_rows?.length ? sample_rows : undefined,
      };
    }),
  }))};
}
