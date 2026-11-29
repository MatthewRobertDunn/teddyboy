"""DICE / hatch / shrink / eyeball-bug mechanic (ROM 0x071D/0x079C/0x1D69/0x1DC6).

Reverse-engineered from "Teddy Boy (USA, Europe).sms" (CRC32 2728FAA3); the full
write-up with every ROM address lives in /workspace/dice/dice_mechanic.md and the
per-frame evidence in /workspace/dice/dyn/sess1 + shoot1..3 (Gearsystem dumps:
VRAM|CRAM|REGS|8KB RAM, RAM base 0xC000).

The mechanic, one frame-exact loop per round:

* Each die is a 3x3 NAMETABLE block (entity types 0-6), NOT a sprite.  The block
  layout is row-major [07 08 09 / 0A f1 f2 / 0D f3 f4]; the four face cells sit
  at (r+1,c+1),(r+1,c+2),(r+2,c+1),(r+2,c+2) and show the pip count.  Face tiles
  cycle 0x90-group -> 0x8C-group -> 0x88-group -> 0x84-group -> erased.
* ONE global scheduler (ROM 0xC041 budget / 0xC042 frames-to-next-tick) is
  shared by every die in the round: init budget 8, first tick after 30 frames,
  then one tick every 40 frames.  A tick decrements the FIRST die record with
  pips>0, hatches one monster from it and repaints its face on the same frame.
* The hatched monster wobbles in place as an 8x8 blob (ROM type 0x11) for
  exactly 16 frames, then promotes to its species (types 1-7) and patrols using
  the shared Enemy code.
* Shooting a monster miniaturises it (type 0x0F): it bounces at +-2 px/frame
  (ROM 0x1D69, velocity +-0x200) for 120 + 3*240 = 840 frames.  PLAYER CONTACT
  with a shrunk monster = collect (+200, ROM 0x1E84).  Letting the timer run out
  turns it into an EYEBALL BUG (type 0x10) which flies away for ~104 frames and
  despawns; the despawn grants the scheduler one extra tick (ROM 0x2EBB).
* The round is clear (ROM 0x071D) when every die has pips==0 (all hatched) AND
  every die-done flag is set (all monsters removed - collected or eyeballed).

Coordinate notes verified against the emulator dumps (sess1 f00680-f00900):
  * object +9 = X, +0xB = Y in WORLD (name-table) coordinates - the player
    record holds (120, 86) = its screen position and the die monsters' records
    hold their world position (SAT = (X-1, Y-vscroll)).
  * the die record +5/+6 hold the hatch point as (X, Y) = the die block's
    TOP-MIDDLE cell ((col+1)*8, row*8): the emerging blob's SAT position lands
    exactly there for all four round-1 dice (the dice_mechanic.md table labels
    +5 "spawn Y" / +6 "spawn X", which is swapped relative to the object write
    at 0x07BF/0x07C8 - the VALUES in dice_state.json are correct).
"""
import game.constants as C
from game import atlas
from game.enemy import Enemy


class Die:
    """One die record (ROM 0xCB82 + 16*index, 16 bytes).

    +0 pips, +1 collected, +2 species, +3/+4 map offset, +5/+6 hatch (X, Y),
    +7 required, +8 done flag.
    """

    def __init__(self, index, etype, species, col, row, map_offset):
        self.index = index
        self.etype = etype                  # entity type = block art (0-6)
        self.species = 7 if species == 8 else species   # ROM 0x07B0 remap
        self.col = col % C.MAP_COLS
        self.row = row % (C.VSCROLL_WRAP // C.TILE)
        self.map_offset = map_offset
        # +7 required: the pip count the block art shows at placement.  Types
        # 1-4 map 1:1 onto the measured face groups; 5/6 reuse the 3/4 groups
        # (SEEDED: no traced round exercises them).
        self.required = {0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 3, 6: 4}.get(etype, 4)
        # +0 pips = required - collected (ROM 0x0C54 at level preset)
        self.pips = self.required
        self.collected = 0                  # +1 (0xCB83+16k)
        self.done = self.required == 0      # +8 (0xCB8A+16k)
        # +5/+6 hatch point = the block's top-middle cell (world coords)
        self.spawn_x = (self.col + 1) * C.TILE
        self.spawn_y = self.row * C.TILE

    # ------------------------------------------------------------ geometry
    def face_cells(self):
        """The four face cells (col, row) of the 3x3 block."""
        return [(self.col + 1, self.row + 1), (self.col + 2, self.row + 1),
                (self.col + 1, self.row + 2), (self.col + 2, self.row + 2)]

    def face_tiles(self, pips=None):
        """(f1, f2, f3, f4) nametable tiles for a pip count (ROM 1.3 table)."""
        return C.DIE_FACE_TILES.get(self.required if pips is None else pips)

    def block_tiles(self, pips=None):
        """The 9 block tiles, row-major [07 08 09 / 0A f1 f2 / 0D f3 f4]."""
        pips = self.pips if pips is None else pips
        face = self.face_tiles(pips)
        if face is None:                    # erased / empty die
            return None
        return [0x07, 0x08, 0x09, 0x0A, face[0], face[1],
                0x0D, face[2], face[3]]


class DiceMonster(Enemy):
    """A monster hatched from a die.  Reuses the shared Enemy patrol code for
    the walking species and adds the ROM lifecycle around it:

      EMERGING (type 0x11)  16 frames of wobble at the hatch point, drawn as
                            the 8x8 blob sprite (SAT pattern 20, measured
                            sess1 f00680), then promotes to its species.
      ALIVE    (types 1-7)  shared Enemy patrol (game/enemy.py); contact kills.
      SHRUNK   (type 0x0F)  8x8, bounces at +-2 px/frame away from the shooter
                            (ROM 0x1D69 +-0x200), lifetime 120+3*240 = 840 f
                            (ROM 0x1DC6); player contact collects it.
      EYEBALL  (type 0x10)  8x8 (BG tile 0x16D, from VRAM 0x2DBF/0x2DBC), flies
                            away in a zig-zag for ~104 f then despawns; contact
                            kills; bullets pass through.
    """

    EMERGING, EYEBALL = 4, 5        # ids beyond Enemy.ALIVE/SHRUNK/COLLECTED/DYING

    def __init__(self, die, manager, variant=0):
        super().__init__(die.species, die.col, die.row, variant)
        # hatch at the die's top-middle cell in WORLD coordinates (see module
        # docstring): object +9 = X, +0xB = Y, SAT = (X-1, Y-vscroll)
        self.wx = die.spawn_x % C.MAP_W_PX
        self.wy = die.spawn_y % C.VSCROLL_WRAP
        self.die = die
        self.manager = manager
        self.type = die.species          # object type = the species (1-7)
        self.species_id = die.species    # object +0x11 species latch
        self.hatch_delay = C.DIE_EMERGE_FRAMES   # exactly 16 frames (ROM 0x11)
        self.hatch_timer = self.hatch_delay
        self.shrink_timer = 0            # ROM +0x1D (init 0x78 on the shot)
        self.shrink_phase = 0            # ROM +0x16 (init 4)
        self.bounce_vx = 0               # ROM +0x12/0x13 = +-0x200
        self.shot_dir = 1
        self.eyeball_frames = 0
        self.evx = C.EYEBALL_SPEED
        self.has_block = False           # the 3x3 block is BG, not this sprite
        # ENEMYPHYS: shrink physics state (shared with Enemy)
        self._shrink_vy_acc = 0
        self._shrink_on_ground = False

    # -------------------------------------------------------------- lifecycle
    def on_shot(self, shot_dir=None):
        """Bullet hit (ROM 0x1D69): type 0x0F, velocity +-0x200 away from the
        shooter, shrunk lifetime timer starts (120f first phase)."""
        if self.state != Enemy.ALIVE or not self.active:
            return False
        self.state = Enemy.SHRUNK
        self.shrink_timer = C.SHRINK_LIFE_FIRST_FRAMES       # 0x78
        self.shrink_phase = C.SHRINK_LIFE_PHASES             # 4
        # knock-back runs along the bullet's travel direction, i.e. away from
        # the player (ROM 0x1D69: velocity sign from the shooter's facing bit)
        d = 1 if shot_dir is None or shot_dir > 0 else -1
        self.bounce_vx = (C.SHRUNK_VX_INIT_8_8 / 256.0) * d
        self.shot_dir = d
        # ENEMYPHYS: initialise shrink physics
        self._shrink_vy_acc = 0
        self._shrink_on_ground = False
        return True

    def update(self, level):
        if not self.active:
            # EMERGING (type 0x11): wobble in place for exactly 16 frames
            # (measured f671 type 0x11 -> f687 species), then promote.
            self.timer += 1
            self.hatch_timer -= 1
            if self.hatch_timer <= 0:
                self.active = True
                self.type = self.species_id                  # ROM 0x1D3C
            else:
                # the blob wanders +-1 px around the hatch point (measured
                # f00831-f00847: X 160->169->175, Y 72->66->72)
                self.wx = (die_wobble_x(self) + self.wx) % C.MAP_W_PX
                self.wy = (die_wobble_y(self) + self.wy) % C.VSCROLL_WRAP
            return
        if self.state == Enemy.SHRUNK:
            self.timer += 1
            self._update_shrunk(level)
            return
        if self.state == self.EYEBALL:
            self.timer += 1
            self._update_eyeball()
            return
        super().update(level)            # ALIVE: shared patrol (game/enemy.py)

    def _update_shrunk(self, level):
        # ROM 0x1DC6: dec +0x1D; on 0 reload 0xF0 and dec +0x16; +0x16 == 0
        # -> 0x1EC4 (eyeball bug).  Total 120 + 3*240 = 840 frames.
        # ENEMYPHYS: the shrunk monster now has bounce physics (gravity +
        # ground bounce + horizontal friction) just like the plain Enemy,
        # using the same 8.8 fixed-point accumulator (ROM 0x1EF4).
        self._shrink_vy_acc = (self._shrink_vy_acc + C.SHRUNK_GRAVITY_8_8) & 0xFFFF

        # horizontal: move + wall bounce
        old_wx = self.wx
        self.wx = (self.wx + self.bounce_vx) % C.MAP_W_PX
        lead = int(self.wx + (C.PLAYER_W if self.bounce_vx > 0 else 0))
        c = lead // C.TILE % C.MAP_COLS
        foot = (int(self.wy) + C.PLAYER_COLLISION_H) // C.TILE % C.MAP_ROWS
        if level.solid(c, foot):
            self.bounce_vx = -self.bounce_vx
            self.wx = old_wx

        # ground test
        foot_row = (int(self.wy) + C.PLAYER_COLLISION_H) // C.TILE % C.MAP_ROWS
        c0 = int(self.wx) // C.TILE % C.MAP_COLS
        on_ground = level.solid(c0, foot_row)

        if on_ground:
            if not self._shrink_on_ground:
                self.bounce_vx *= C.SHRUNK_FRICTION_NUM / C.SHRUNK_FRICTION_DEN
                self._shrink_vy_acc = C.SHRUNK_BOUNCE_VY_8_8 & 0xFFFF
                self._shrink_on_ground = True
            else:
                if 0x0040 <= self._shrink_vy_acc <= 0x7FFF:
                    self._shrink_vy_acc = C.SHRUNK_BOUNCE_VY_8_8 & 0xFFFF
                    self.bounce_vx *= C.SHRUNK_FRICTION_NUM / C.SHRUNK_FRICTION_DEN
        else:
            self._shrink_on_ground = False
            self.wy = (self.wy + C.SHRUNK_TERMINAL_FALL_PX) % C.VSCROLL_WRAP

        # at rest
        if (abs(self.bounce_vx) * 256.0 <= C.SHRUNK_REST_VX_THRESH_8_8
                and self._shrink_on_ground):
            self.bounce_vx = 0.0
            self._shrink_vy_acc = C.SHRUNK_BOUNCE_VY_8_8 & 0xFFFF

        self.shrink_timer -= 1
        if self.shrink_timer <= 0:
            self.shrink_phase -= 1
            if self.shrink_phase <= 0:
                self.manager.to_eyeball(self)            # ROM 0x1EC4
                return
            self.shrink_timer = C.SHRINK_LIFE_PHASE_FRAMES   # 0xF0

    def _update_eyeball(self):
        # ROM 0x2CF2 fly-away chain (0x10 -> 0x16 -> 0x1B -> 0x17 -> 0x18 ->
        # despawn, measured 2159->2262 = ~104 frames): a zig-zag at +-2 px/f.
        self.eyeball_frames += 1
        self.wx = (self.wx + self.evx) % C.MAP_W_PX
        self.wy = (self.wy - C.EYEBALL_SPEED // 2) % C.VSCROLL_WRAP
        if self.eyeball_frames % 24 == 0:                # phase flips
            self.evx = -self.evx
        if self.eyeball_frames >= C.EYEBALL_LIFE_FRAMES:
            self.manager.despawn_eyeball(self)           # ROM 0x2EBB

    # --------------------------------------------------------------- queries
    def can_collect(self):
        """Only a SHRUNK monster may be collected by contact (ROM 0x066B)."""
        return self.state == Enemy.SHRUNK

    def is_lethal(self):
        """Contact with a full-sized monster or an eyeball bug kills (0x066B)."""
        return self.active and self.state in (Enemy.ALIVE, self.EYEBALL)

    # ------------------------------------------------------------------ draw
    def draw(self, surf, cam, spr_pal, vscroll=C.VSCROLL_Y):
        if self.state == Enemy.COLLECTED:
            return
        x, y = self.screen_pos(cam, vscroll)
        if not self.active:              # EMERGING: 8x8 blob, SAT pattern 20
            surf.blit(atlas.sprite_pattern(C.DIE_BLOB_PATTERN, spr_pal),
                      (x - 1, y + 1))    # SAT = (X-1, Y) + the SMS +1 rule
            return
        if self.state == self.EYEBALL:
            # eyeball bug: 8x8, patterns 0x2DBF/0x2DBC -> BG tile 0x16D
            surf.blit(atlas.bg_tile(C.NAMETABLE_TILE_BASE | C.EYEBALL_TILE,
                                    spr_pal), (x, y + 1))
            return
        if self.state == Enemy.SHRUNK:
            img = atlas.sprite_pattern(C.DIE_BLOB_PATTERN, spr_pal)
            surf.blit(img, (x + 4, y + 9))
            return
        super().draw(surf, cam, spr_pal, vscroll)    # ALIVE walker art


def die_wobble_x(m):
    """Emerging wobble, horizontal component (cosmetic, see measured drift)."""
    return 1 if (m.hatch_delay - m.hatch_timer) % 8 < 4 else -1


def die_wobble_y(m):
    """Emerging wobble, vertical component."""
    return 1 if (m.hatch_delay - m.hatch_timer) % 8 >= 4 else -1


class DiceManager:
    """Owns the die records, the shared hatch scheduler, the timer unit and
    the round-clear predicate (ROM 0x071D/0x079C/0x1E84/0x2EBB)."""

    def __init__(self, level, surface, bg_pal, enemies):
        self.level = level
        self.surface = surface
        self.bg_pal = bg_pal
        self.enemies = enemies           # the shared EnemyManager list
        self.dice = []
        self.events = []                 # (frame, event) log for verification
        self.frame = 0
        # ---- scheduler (ROM 0xC041 budget / 0xC042 frames-to-next-tick)
        self.budget = C.DIE_TICK_BUDGET_INIT          # 8 (measured sess1)
        self.frames_to_tick = C.DIE_TICK_FIRST_FRAMES  # 0x1E (ROM 0x1E8B)
        self.spawns = 0                                # facing alternation
        # ---- round timer unit (ROM 0xC030=0x32, 0xC031 counter)
        self.timer_unit = C.TIMER_UNIT_INIT
        self.unit_expired = False
        self.unit_expiry_count = 0                     # ROM 0xC031
        # ---- eyeball counters (ROM 0xC047 live / 0xC048 total)
        self.eyeballs_alive = 0
        self.eyeballs_total = 0
        self._build(level)

    # ---------------------------------------------------------------- setup
    def _build(self, level):
        """Die records from the round's entity list (types 0-6) + block stamp."""
        for e in level.entities:
            if e['type'] > 6:
                continue
            die = Die(len(self.dice), e['type'], e.get('hi_nibble', 0),
                      e['col'], e['row'], e['row'] * C.MAP_COLS + e['col'])
            self.dice.append(die)
            self._stamp_block(die)

    def _cells(self, die):
        """The 9 (col, row) cells of the die's 3x3 block, row-major."""
        return [((die.col + i % 3) % C.MAP_COLS,
                 (die.row + i // 3) % C.MAP_ROWS) for i in range(9)]

    def _blit(self, col, row, tile_byte):
        """Paint one nametable tile into the world surface (both the map row
        and its pre-wrapped copy, as the ROM's name table holds 28 rows)."""
        col %= C.MAP_COLS
        base = row % C.MAP_ROWS
        for rr in (base, base + C.MAP_ROWS):
            if rr >= C.VSCROLL_WRAP // C.TILE:
                break
            self.surface.blit(
                atlas.bg_tile(C.NAMETABLE_TILE_BASE | tile_byte, self.bg_pal),
                (col * C.TILE, rr * C.TILE))

    def _stamp_block(self, die, pips=None):
        """Place/refresh the 3x3 block: solidity bytes (bit 7 set = solid, the
        measured head-bump rule) + the face tiles."""
        tiles = die.block_tiles(pips)
        if tiles is None:
            return
        for (c, r), t in zip(self._cells(die), tiles):
            self.level.block_bytes[r][c] = t
            self._blit(c, r, t)

    def _erase_die(self, die):
        """Last pip hatched (ROM f792): the 9 cells return to the underlying
        map - rows r..r+1 go blank, row r+2 restores the platform edge that
        Level.cell_tile() paints above a solid row."""
        for (c, r) in self._cells(die):
            self.level.block_bytes[r][c] = 0
            self.level.repaint_tile(c, r)

    # ---------------------------------------------------------------- update
    def update(self):
        """One frame: scheduler tick, timer unit.  Returns the event log."""
        self.frame += 1
        ev = []
        # timer unit (ROM 0x1EEB): dec per frame, refill 0x32 per collect.
        # Nothing visible happens on expiry in the traced sessions (the TIME
        # bar is the authoritative timer), so it is an internal counter.
        self.timer_unit = (self.timer_unit - 1) & 0xFF
        if self.timer_unit == 0:
            self.unit_expired = True
            self.unit_expiry_count += 1
            ev.append((self.frame, 'timer_unit_expired'))
        # scheduler: every frame dec frames-to-next-tick; on 0 reload 40, dec
        # the budget and fire ONE tick (ROM 0x071D/0x079C)
        if self.budget > 0:
            self.frames_to_tick -= 1
            if self.frames_to_tick <= 0:
                self.frames_to_tick = C.DIE_TICK_PERIOD_FRAMES   # 0x28
                self.budget -= 1
                ev.extend(self._tick())
        self.events.extend(ev)
        return ev

    def _tick(self):
        """One hatch tick: dec the FIRST die with pips>0, spawn one monster,
        repaint its face (ROM 0x079C + 0x07D3)."""
        die = next((d for d in self.dice if d.pips > 0), None)
        if die is None:
            return []
        die.pips -= 1
        ev = [(self.frame, 'tick die=%d pips=%d' % (die.index, die.pips))]
        if die.pips == 0:
            self._erase_die(die)
            ev.append((self.frame, 'die %d erased' % die.index))
        else:
            self._stamp_block(die, die.pips)
        # spawn: skipped when the 8 monster slots are full, but the pip is
        # still spent (ROM scans k4-k11 for a free record)
        if die.species > 0 and self._live_monsters() < C.DIE_MONSTER_SLOTS:
            m = DiceMonster(die, self, variant=self.spawns)
            self.spawns += 1
            self.enemies.enemies.append(m)
            ev.append((self.frame, 'hatch die=%d species=%d at (%d,%d)'
                       % (die.index, die.species, die.spawn_x, die.spawn_y)))
        elif die.species > 0:
            ev.append((self.frame, 'hatch skipped (object list full)'))
        return ev

    def _live_monsters(self):
        return sum(1 for e in self.enemies.enemies
                   if isinstance(e, DiceMonster)
                   and e.state != Enemy.COLLECTED)

    # ------------------------------------------------------------- lifecycle
    def collect(self, monster):
        """Player contact with a shrunk die monster (ROM 0x1E84).  Returns
        False for anything that is not a collectible dice monster."""
        if not isinstance(monster, DiceMonster) or \
                monster.state != Enemy.SHRUNK:
            return False
        monster.state = Enemy.COLLECTED
        die = monster.die
        die.collected += 1
        if die.collected >= die.required:            # ROM 0x1EB5/0x1EE5
            die.done = True                          # ROM 0x1EB9
        # re-arm: budget += 1 and frames-to-next-tick = 30 (ROM 0x1E84-0x1E8B:
        # `inc (hl)` - each removal grants ONE more hatch tick, not a refill
        # to 8; the 8-tick budget is the round-init value)
        self.budget += 1
        self.frames_to_tick = C.DIE_TICK_FIRST_FRAMES
        # round timer unit refill (ROM 0x1E8D-0x1E93)
        self.timer_unit = C.TIMER_UNIT_INIT
        self.unit_expired = False
        self.events.append((self.frame, 'collect die=%d collected=%d'
                            % (die.index, die.collected)))
        return True

    def to_eyeball(self, monster):
        """Shrunk expiry (ROM 0x1EC4): type 0x10 eyeball bug.  NO timer refill
        on this path; the die's collected count still increments (0x1EE0) so
        the round can clear without collecting everything."""
        monster.state = DiceMonster.EYEBALL
        monster.eyeball_frames = 0
        monster.evx = C.EYEBALL_SPEED
        self.eyeballs_alive += 1                     # ROM 0xC047
        self.eyeballs_total += 1                     # ROM 0xC048
        die = monster.die
        die.collected += 1
        if die.collected >= die.required:
            die.done = True
        self.events.append((self.frame, 'eyeball die=%d' % die.index))

    def despawn_eyeball(self, monster):
        """Eyeball despawn (ROM 0x2EBB): C047--, and the scheduler budget
        gains one extra hatch tick."""
        monster.state = Enemy.COLLECTED              # despawned (type 0x00)
        self.eyeballs_alive = max(0, self.eyeballs_alive - 1)
        self.budget += 1                             # ROM 0x2EBF: inc (hl)
        self.events.append((self.frame, 'eyeball despawn (budget+1)'))

    # -------------------------------------------------------- round clearing
    def round_clear(self):
        """ROM 0x071D: the round is clear when every die has pips==0 (all
        hatched) AND every die-done flag is set (all monsters removed)."""
        return bool(self.dice) and \
            all(d.pips == 0 for d in self.dice) and \
            all(d.done for d in self.dice)

    def bonus_eligible(self):
        """ROM 0x074C: on a clear with no eyeball bugs alive the bonus game
        state (0xC016=4) is entered, otherwise the round completes."""
        return self.round_clear() and self.eyeballs_alive == 0
