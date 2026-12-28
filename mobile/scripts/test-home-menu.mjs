import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const home = readFileSync(
  new URL('../src/screens/HomeScreens.tsx', import.meta.url), 'utf8');

// The NEXT SIGNUP hero keeps the menu line and Menu action.
assert.ok(home.includes('NEXT SIGNUP'));
assert.ok(home.includes("'Menu not chosen yet — tap Menu below to choose.'"));
assert.ok(home.includes('title="Menu"'));
// No duplicate menu widget below the hero.
assert.ok(!home.includes('Menu planning'));
assert.ok(!home.includes('No menu chosen yet. Pick one'));
// Needing-help rows never ask other families for a menu.
assert.ok(!home.includes("'Needs menu'"));
assert.ok(!home.includes("'needs_menu'"));
console.log('home menu tests passed');
