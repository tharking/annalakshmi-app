import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import {
  addedFamiliesText, distanceMiles, mappedNamesFromResponse,
  missingCoordinatesText, nearbyMappingNote, nearbyShelters,
  parseCoordinates,
} from '../src/utils/nearbyShelters.ts';

const read = (path) => readFileSync(
  new URL(`../${path}`, import.meta.url), 'utf8');

// Fictional shelters: A-B ~3.5 mi, B-C ~9 mi, A-C ~12 mi, so C is
// a neighbor of B but NOT of A (direct radius, no chaining).
const a = { id: 'a', name: 'Alpha', latitude: 47.60, longitude: -122.30 };
const b = { id: 'b', name: 'Beta', latitude: 47.65, longitude: -122.30 };
const c = { id: 'c', name: 'Gamma', latitude: 47.78, longitude: -122.30 };
const far = { id: 'd', name: 'Delta', latitude: 48.60, longitude: -122.30 };
const noCoords = { id: 'e', name: 'Epsilon', latitude: null, longitude: null };
const closed = { id: 'f', name: 'Zeta', latitude: 47.61,
  longitude: -122.30, is_active: false };
const all = [a, b, c, far, noCoords, closed];

assert.ok(distanceMiles(a, b) < 10 && distanceMiles(a, c) > 10);
assert.equal(distanceMiles(a, noCoords), undefined);
assert.deepEqual(nearbyShelters(a, all).map((s) => s.name), ['Beta']);
assert.deepEqual(nearbyShelters(b, all).map((s) => s.name),
  ['Alpha', 'Gamma']);
assert.deepEqual(nearbyShelters(noCoords, all), []);
assert.equal(
  nearbyMappingNote(a, all),
  'Your family will also be mapped to other nearby shelters '
  + 'within 10 miles: Beta.');
assert.equal(
  nearbyMappingNote(b, all, 'This family'),
  'This family will also be mapped to other nearby shelters '
  + 'within 10 miles: Alpha, Gamma.');
// No coordinates / no pick: generic note, never guessed names.
assert.equal(
  nearbyMappingNote(noCoords, all),
  'Your family will also be mapped to other nearby shelters '
  + 'within 10 miles.');
assert.equal(
  nearbyMappingNote(undefined, all),
  'Your family will also be mapped to other nearby shelters '
  + 'within 10 miles.');
assert.equal(nearbyMappingNote(far, all),
  'No other shelters are within 10 miles of Delta.');
assert.equal(missingCoordinatesText(noCoords),
  'Add coordinates to auto-map nearby families.');
assert.equal(missingCoordinatesText(a), undefined);
assert.equal(addedFamiliesText({ added_family_count: 3 }),
  'Added 3 families from nearby shelters.');
assert.equal(addedFamiliesText({ nearby_families_added: 1 }),
  'Added 1 family from nearby shelters.');
assert.equal(addedFamiliesText({}), undefined);
assert.deepEqual(
  mappedNamesFromResponse({ mapped_shelter_names: ['Alpha'] }),
  ['Alpha']);
assert.deepEqual(mappedNamesFromResponse({}), []);

// No main/primary family shelter anywhere in mobile src. The only
// allowed main_shelter_id strings are the two transition aliases
// sent alongside nearby_shelter_id in the API client.
const srcFiles = [];
const walk = (dir) => {
  for (const entry of readdirSync(new URL(dir, import.meta.url),
    { withFileTypes: true })) {
    const path = `${dir}${entry.name}`;
    if (entry.isDirectory()) walk(`${path}/`);
    else if (/\.(ts|tsx)$/.test(entry.name)) srcFiles.push(path);
  }
};
walk('../src/');
let aliasCount = 0;
for (const file of srcFiles) {
  const text = read(file.replace('../', ''));
  assert.ok(!/main shelter/i.test(text), `${file}: main shelter copy`);
  assert.ok(!/is_main|mainShelter|preferred_shelter|prefers_this/
    .test(text), `${file}: main/preferred logic`);
  aliasCount += (text.match(/main_shelter_id/g) ?? []).length;
}
assert.equal(aliasCount, 2, 'only the two transition aliases');

const client = read('src/api/client.ts');
assert.equal((client.match(/nearby_shelter_id:/g) ?? []).length, 2,
  'nearby_shelter_id sent for family + organizer turn-on');

const picker = read('src/components/NearbyShelterPicker.tsx');
assert.ok(picker.includes('Select a nearby shelter'));
assert.ok(picker.includes('nearbyMappingNote'));
// Same picker: My shelters (also Profile > shelters), family
// auto-scheduling card, organizer volunteer page.
assert.ok(read('src/screens/VolunteerScreens.tsx')
  .includes('<NearbyShelterPicker'), 'My shelters picker');
assert.ok(read('src/components/guardrails.tsx')
  .includes('<NearbyShelterPicker'), 'auto-scheduling picker');
assert.ok(read('src/screens/RoleScreens.tsx')
  .includes('<NearbyShelterPicker'), 'organizer picker');
assert.ok(read('src/screens/MainScreens.tsx')
  .includes('Shelters we serve:'), 'Profile shelters row');
assert.ok(read('src/screens/VolunteerScreens.tsx')
  .includes('Shelters we serve'), 'My shelters heading');

// Per-shelter leave, plain copy; last-shelter copy only.
const volunteer = read('src/screens/VolunteerScreens.tsx');
assert.ok(volunteer.includes("last shelter"));
assert.ok(!volunteer.includes('label="Main'), 'no main chip');

// Volunteer search copy says shelter, not main shelter.
assert.ok(read('src/screens/RoleScreens.tsx')
  .includes('placeholder="Name, member, phone, shelter"'));
assert.ok(read('src/screens/CoordinatorScreens.tsx')
  .includes('placeholder="Family, member, phone, shelter"'));

// Shelter create/edit result + missing-coordinates flag.
const role = read('src/screens/RoleScreens.tsx');
assert.ok(role.includes('addedFamiliesText'));
assert.ok(role.includes(
  'Add coordinates to auto-map nearby families.'));
assert.ok(read('src/screens/ShelterIssuesScreen.tsx')
  .includes('Add coordinates to auto-map nearby families'));
// That issue opens the shelter edit section, so it needs the fields.
const detail = read('src/screens/FamilyShelterDetailScreens.tsx');
const editForm = detail.slice(detail.indexOf('function ShelterEditSection'),
  detail.indexOf('function ShelterClosureSection'));
for (const field of ['latitude', 'longitude']) {
  assert.ok(editForm.includes(`set('${field}', v)`), `${field} field`);
  assert.ok(editForm.includes(`${field}: coords.${field}`), `${field} saved`);
}
assert.deepEqual(parseCoordinates(' 47.5810 ', '-122.1582'),
  { latitude: 47.581, longitude: -122.1582 });
assert.deepEqual(parseCoordinates('', ' '),
  { latitude: null, longitude: null });
assert.match(parseCoordinates('47.58', '').error, /both/);
for (const [lat, lng] of [['91', '0'], ['0', '-181'], ['north', '0']]) {
  assert.match(parseCoordinates(lat, lng).error, /look wrong/);
}

// Grouped Signup copy: first shelter, never main.
const main = read('src/screens/MainScreens.tsx');
assert.ok(main.includes('Shelters on this Signup'));
assert.ok(main.includes('addable_shelters'));
assert.ok(main.includes('viewer_cancelled_invite'));
assert.ok(!main.includes('now the main'));

console.log('nearby-shelters: ok');
