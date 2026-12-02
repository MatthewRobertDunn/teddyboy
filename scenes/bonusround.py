"""BONUS ROUND - the treasure hunt (ROM state 0x86, /workspace/bonusround/).

A separate bonus level: 20 stationary dice in a 5x4 grid on striped platforms
(ROM 0x3C96 map / 0x3CCD entity list).  The hatch scheduler is OFF, so the
dice never hatch.  Shooting a die breaks it in ONE shot and reveals the hidden
item (ROM 0x1C6C hook -> 0x3E3B dispatcher):

  * items 1-6 (cigarettes/beer/sneakers x2/bear/monster) -> 2x2 icon drawn at
    the die's centre, item id pushed onto the 12 chain slots (0xCE00..0xCE0B);
  * item 7 = snail -> eyeball bug flies off (no chain slot);
  * item 8 = live green denden (lethal on contact -> SPECIAL BONUS 120PTS).

Chain scoring (ROM 0x36D3/0x386E/0x3768/0x378D): two identical items in a row
score the pair value, a solo scores the single value.  Table index
L = 0x11 + 3*(item-1) + count, points = 10 x BCD at ROM 0x355C+3L.

Exit: 12 prize reveals, TIME bar exhausted, or death -> tally -> next round.
"""
import random

import game.constants as C
from game import atlas
from game.dice import DiceMonster, DiceManager
from game.enemy import Enemy
from game.level import Level
from game.player import Player
from game.projectile import BulletManager
from game.hud import Hud
from scenes import Scene


# The bonus round's snail eyeball (item 7) runs the SAME shared object code as
# a normal-play eyeball (ROM 0x2CF2/0x2DC1/0x2EFA/0x2E30/0x2E82/0x2EBB):
# measured /tmp/br11 f980-f1196 shows the identical 0x1A -> 0x10 -> 0x16 -> 0x1B
# -> 0x17 -> 0x18 chain with the 0x2D20 anchor (phase 27, vx 0x0200, vy 0x015E)
# and the 0x2ECB type-0x18 init (phase 0x10, X = *(0xC044)+8, Y = 176).  The
# only bonus-specific wiring is the spawn (0x3E6D/0x3EFF/0x3F5F) and the
# three places the shared code branches on 0xC016 == 0x86 (see DiceMonster):
#   * the 0x18 bite init phase = 0x10 (0x2ED8), not (min(C048,8)+1)/2+1;
#   * the bite calls the bonus bar routine l3955h (0x2EB8) instead of l149Bh;
#   * 0xC047/0xC048 are never incremented here (0x1EC4 is normal-play only).


class _StubEnemies:
    """Empty enemy list for the bonus eyeball host.

    The bonus round has no hatched monsters (the scheduler is OFF), so the
    host's ``enemies`` list is never walked - it only exists so the
    DiceManager constructor has something to hold.
    """

    enemies = []


class _BonusEyeballHost(DiceManager):
    """The DiceManager used ONLY as the eyeball host in the bonus round.

    The bonus scene owns its own die records (BonusDie) and stamps the 3x3
    blocks itself, so no die is built here - the ROM's bonus round runs the
    hatch scheduler OFF (C041/C042 = 0x00, measured every frame of br2/br11),
    so the only manager methods the shared eyeball chain needs are the anchor
    (to_eyeball), the bar endpoint (bar_end_x), the bite (bite_timer) and the
    despawn (despawn_eyeball) - all inherited unchanged from DiceManager.
    ``to_eyeball(monster, bonus=True)`` also sets ``bonus_round`` here, which
    is what makes the shared type-0x18 init take the ROM 0x2ED8 branch (fixed
    bite phase 0x10).
    """

    def _build(self, level):
        pass

    def bar_ptr_low(self):
        """ROM 0x2EA3-0x2EA8 (refuse the bite at the last biteable cell) is
        the NORMAL-play branch of the type-0x18 handler only.  The bonus
        branch (0x2EB8) always bites: it jumps to l3955h, whose own
        `cp 082h / jp z,0x363A` ends the bonus at that cell instead.  The
        bonus scene implements that as its ``bar_px <= BONUS_BAR_EXHAUSTED_PX``
        exit, so the bonus host never reports the "last biteable cell"
        pointer and the shared handler always lets the bite through.
        """
        return 0x8C                      # the full-bar pointer (never 0x82)


class _BonusEyeballDie:
    """Die-record fields DiceMonster's constructor and to_eyeball() read
    (ROM sub_0BF6 +0/+2/+5/+6).  The bonus snail eyeball is NOT a hatched
    monster - it is spawned as object type 0x1A with a sprite-block
    configuration (+2 = 5), never a species - so its species byte is never
    dispatched on.  Enemy __init__ still requires a legal 1..7 value, so any
    valid species works; the shared chain dispatches on type 0x10..0x18 only.
    """

    __slots__ = ('index', 'species', 'col', 'row', 'spawn_x', 'spawn_y',
                 'collected', 'required', 'done')

    def __init__(self, die):
        self.index = die.index
        self.species = 1                    # never dispatched on
        self.col = die.col
        self.row = die.row
        # ROM record +5/+6: spawn X = (col+1)*8, spawn Y = row*8
        self.spawn_x = (die.col + 1) * C.TILE
        self.spawn_y = die.row * C.TILE
        # the shared to_eyeball() marks the die collected (ROM 0x1EE0); the
        # bonus dice never hatch, so this record just has to be inert.
        self.collected = 0
        self.required = 0xFF
        self.done = False


class BonusEyeball(DiceMonster):
    """The bonus-round snail eyeball (ROM 0x3E6D -> 0x3EFF -> 0x3F58 -> 0x2D20).

    The reveal spawns an object of type 0x1A at X = (col+1)*8, Y = row*8+6 in
    WORLD coordinates (measured /tmp/br11 f980: rec 17, col 8 row 24 -> X=72,
    Y=198); the 0x1A handler (0x3F5F) turns it into the shared type-0x10
    eyeball on the next frame and the shared 0x2D20 anchor arms the fly-away.
    The one-frame 0x1A state is the bonus-only prelude; everything after it is
    the shared chain (DiceMonster._update_eyeball), so the bonus scene only has
    to tick this object and draw it with the snail's own sprite pattern.
    """

    EB_BONUS_SPAWN = 0x1A                   # ROM object type 0x1A (one frame)

    def __init__(self, die, manager):
        super().__init__(_BonusEyeballDie(die), manager,
                         variant=0, spawn_batch=1, timer_b=1)
        # ROM 0x3EFF: the object Y gets an extra +6 over the record's +6.
        self.wy += 6
        self.active = True                       # no emerge phase in the bonus
        self.state = self.EB_BONUS_SPAWN        # type 0x1A (one frame)

    def update(self, level):
        if self.state == self.EB_BONUS_SPAWN:
            # ROM 0x3F5F: the 0x1A handler flips the object to the shared
            # type-0x10 eyeball (no position change).  to_eyeball(bonus=True)
            # performs the 0x1EC4/0x2D20 switch and leaves +0x01 bit0 clear,
            # so the NEXT update is the 0x2D20 anchor frame - exactly the
            # native f981 (flip) -> f982 (anchor, no motion) -> f983 (move).
            self.manager.to_eyeball(self, bonus=True)
            return
        super().update(level)


class BonusDie:
    """One stationary die in the bonus grid (ROM 0xCB82+16k record)."""

    def __init__(self, index, col, row, pips, item):
        self.index = index
        self.col = col % C.MAP_COLS
        self.row = row % C.MAP_ROWS
        self.pips = pips              # +0 face type (1..6)
        self.item = item              # +2 hidden item id (1..8)
        self.shot = False             # broken by a bullet

    def face_cells(self):
        """The four face cells (col,row) of the 3x3 block."""
        return [(self.col + 1, self.row + 1), (self.col + 2, self.row + 1),
                (self.col + 1, self.row + 2), (self.col + 2, self.row + 2)]

    def block_tiles(self):
        """The 9 block tiles, row-major [07 08 09 / 0A f1 f2 / 0D f3 f4].

        ``self.pips`` is the record's pips nibble, which is also the block-art
        index (ROM 0x529D + 9*pips), so every pip count 1-6 has its own face
        group - no fallback to the 4-pip group (the old default).
        """
        face = C.DIE_FACE_TILES.get(self.pips)
        if face is None:                    # erased / empty die
            return None
        return [0x07, 0x08, 0x09, 0x0A, face[0], face[1],
                0x0D, face[2], face[3]]

    def icon_tiles(self):
        """The 2x2 item icon tiles (ROM 0x3EE9 + 4*(item-1))."""
        return C.BONUS_ITEM_ICONS.get(self.item)


def randomise_items(rng=None):
    """ROM sub_3D0A: randomise some item ids with the Z80 R register.

    Static ROM items are 1..6 (= the pip counts); the randomiser overwrites
    some with 7 (snail) / 8 (denden) - the "luck" element.
    """
    rng = rng or random
    items = [b >> 4 for b, _ in C.BONUS_STATIC_DICE]
    items[rng.choice(C.BONUS_DENDEN_SLOTS)] = 8
    items[rng.choice(C.BONUS_SNAIL_SLOTS_A)] = 7
    items[rng.choice(C.BONUS_SNAIL_SLOTS_B)] = 7
    for group in C.BONUS_EXTRA_GROUPS:
        for k in group:
            if k < len(items) and rng.random() < 0.5:
                items[k] = rng.choice([7, 8])
    return items


def record_from_hit(x_px, y_px):
    """ROM 0x1C6C: die record index k = n_col + 4*n_row from a hit pixel.

    n_col from the horizontal pixel (steps of 0x40, valid bands 0x08-0x37,
    0x48-0x77, 0x88-0xB7, 0xC8-0xF7); n_row from the vertical pixel
    (steps of 0x28, valid bands 0x28-0x37, ..., 0xC8-0xD7).
    """
    n_col = 0
    a = x_px & 0xF8
    while a >= 0x38 and n_col < 4:
        a = (a - 0x40) & 0xFF
        n_col += 1
    if not (8 <= a < 0x38):
        return None
    n_row = 0
    b = y_px & 0xF8
    while b >= 0x38 and n_row < 5:
        b = (b - 0x28) & 0xFF
        n_row += 1
    if not (0x28 <= b < 0x38):
        return None
    return n_col + 4 * n_row


class BonusRoundScene(Scene):
    """The interactive treasure hunt (ROM state 0x86)."""

    name = 'bonusround'

    def __init__(self, app):
        super().__init__(app)
        self.level = None
        self.level_surface = None
        self.pal = None
        self.player = None
        self.bullets = None
        self.hud = None
        self.dice = []
        self.items = []
        self.chain = []            # ROM 0xCE00..0xCE0B (12 chain slots)
        self.c04e = 0              # ROM 0xC04E (reveals / chain write index)
        self.c04f = 0              # ROM 0xC04F (bit0 end, bit1 death, bit2 special, bit3 perfect)
        self.cam = 0
        self.frame_in_scene = 0
        self.mode = 'play'         # play | tally | message
        self.tally_frame = 0
        self.message_frame = 0
        self.death = False
        self.special_120 = False
        self.perfect = False
        self.per_item = [0] * 6    # per-item points (for the tally screen)
        self.total = 0
        self.denden = None         # live denden sprite (item 8), if spawned
        self.eyeballs = []         # bonus snail eyeballs (item 7), if spawned
        self.eyeball_host = None   # _BonusEyeballHost (the shared eyeball host)

    # ------------------------------------------------------------- set-up
    def enter(self):
        """(Re)initialise the bonus round. Called by the app on every entry."""
        # BONUSROUND: the bonus round runs the ROM's bonus pattern RELOAD -
        # tiles 352-375 hold the item icons here, not the title logo - so the
        # whole playfield is painted from atlas.BG_BANK_BONUS.
        self.level = Level(C.BONUS_ROUND_LEVEL,
                           bg_bank=atlas.BG_BANK_BONUS)       # BONUSROUND
        # BONUSROUND: the ROM loads its own CRAM for the bonus PLAYFIELD - the
        # 16 BG bytes at ROM 0x3986 (one of the three 0x3973 init blocks;
        # measured /tmp/br2/f00900 CRAM[0..15] = 38 22 3f 00 04 3c 01 0f 0b 06
        # 30 0c 08 03 20 2a), with the boot sprite palette and CRAM[16] = 0x35.
        # The tally/message screens use the separate 'bonus_tally' state
        # (CRAM[0] = 0x35), so this one must not be reused for them.
        self.pal = self.app.palette('bonus')                  # BONUSROUND
        self.level_surface = self.level.build_surface(self.pal[0])
        # player: sprite fixed at screen (120, 86), world scrolled so the
        # player stands on the bottom platform (ROM vscroll 0xC023 = 0x68)
        self.player = Player()
        self.player.reset(86, facing_left=True)
        self.player.vscroll = C.BONUS_VSCROLL                 # BONUSROUND
        self.cam = 0
        self.bullets = BulletManager()
        self.hud = Hud(self.state)
        # BONUSROUND: faster TIME-bar drain (ROM 0xC037 = 0x30 = 48 frames/px)
        self.hud.bar_divider = C.BONUS_TICK_FRAMES_PER_PX     # BONUSROUND
        self.hud.timer_frames = C.TIMER_START_UNITS * 256
        # ---- EYEBALL host (ROM 0x2CF2..0x2EBB) -----------------------------
        # The bonus snail eyeball runs the shared fly-away chain, so it needs
        # the same DiceManager host a normal-play eyeball uses: the HUD for the
        # bar bite (l3955h/0x149B) and the camera/vscroll for the 0x2D20
        # anchor.  The bonus round's own dice (BonusDie) are NOT built here -
        # the hatch scheduler is OFF (C041/C042 = 0x00).
        self.eyeball_host = _BonusEyeballHost(self.level, self.level_surface,
                                              self.pal[0], _StubEnemies())
        self.eyeball_host.hud = self.hud
        # build the 20 dice and stamp their 3x3 blocks (no hatching)
        self.items = randomise_items()
        self.dice = []
        for i, (byte, offset) in enumerate(C.BONUS_STATIC_DICE):  # BONUSROUND
            pips = byte & 0x0F
            col = offset % C.MAP_COLS
            row = offset // C.MAP_COLS
            die = BonusDie(i, col, row, pips, self.items[i])
            self.dice.append(die)
            self._stamp_block(die)
        self.chain = []
        self.c04e = 0
        self.c04f = 0
        self.mode = 'play'
        self.tally_frame = 0
        self.message_frame = 0
        self.frame_in_scene = 0
        self.death = False
        self.special_120 = False
        self.perfect = False
        self.per_item = [0] * 6
        self.total = 0
        self.denden = None
        self.eyeballs = []
        self.audio.play_song('bonus')
        self.audio.play_sfx('0x92')      # ROM bonus-init SFX 0x92

    @property
    def eyeball(self):
        """The most recent bonus snail eyeball (kept for the test suite)."""
        return self.eyeballs[0] if self.eyeballs else None

    def _stamp_block(self, die):
        """Paint the 3x3 die block into block_bytes + the world surface."""
        tiles = die.block_tiles()
        if tiles is None:                    # erased / empty die
            return
        for i, t in enumerate(tiles):
            c = (die.col + i % 3) % C.MAP_COLS
            r = (die.row + i // 3) % C.MAP_ROWS
            self.level.block_bytes[r][c] = t
            self._blit(c, r, t)

    def _blit(self, col, row, tile_byte):
        """Paint one nametable tile into the world surface (both wrapped rows)."""
        col %= C.MAP_COLS
        base = row % C.MAP_ROWS
        for rr in (base, base + C.MAP_ROWS):
            if rr >= C.VSCROLL_WRAP // C.TILE:
                break
            self.level_surface.blit(
                atlas.bg_tile(C.NAMETABLE_TILE_BASE | tile_byte, self.pal[0],
                              bank=atlas.BG_BANK_BONUS),
                (col * C.TILE, rr * C.TILE))

    def _erase_die(self, die):
        """ROM 0x3EB5: erase the 3x3 block (die gone, platform restored)."""
        for i in range(9):
            c = (die.col + i % 3) % C.MAP_COLS
            r = (die.row + i // 3) % C.MAP_ROWS
            self.level.block_bytes[r][c] = 0
            self.level.repaint_tile(c, r)

    def _draw_icon(self, die):
        """ROM 0x3EE9: draw the 2x2 item icon at the die's centre cells."""
        icon = die.icon_tiles()
        if icon is None:
            return
        cells = [(die.col + 1, die.row + 1), (die.col + 2, die.row + 1),
                 (die.col + 1, die.row + 2), (die.col + 2, die.row + 2)]
        for (c, r), t in zip(cells, icon):
            self._blit(c, r, t)

    # -------------------------------------------------------------- update
    def update(self, inp):
        if inp.pressed('pause'):
            return 'pause'
        if inp.pressed('mute'):
            self.audio.toggle_mute()
        super().update(inp)
        self.frame_in_scene += 1
        if self.mode == 'play':
            return self._update_play(inp)
        if self.mode == 'message':
            return self._update_message(inp)
        return self._update_tally(inp)

    def _update_play(self, inp):
        # 1. jump (same ROM rules as normal play)
        if self.player.want_jump(inp):
            self.player.jump(inp)
        # 2. horizontal walk (world scrolls, player screen X locked)
        cam0 = self.cam
        if self.player.state == self.player.STATE_JUMP and self.player.air_dir:
            d = self.player.walk(self.level, self.player.air_dir,
                                 self.cam, vscroll=self.player.vscroll)
        elif inp.down('right'):
            d = self.player.walk(self.level, +1, self.cam,
                                 vscroll=self.player.vscroll)
            self.player.walk_anim_frame = 1 if d else 0
        elif inp.down('left'):
            d = self.player.walk(self.level, -1, self.cam,
                                 vscroll=self.player.vscroll)
            self.player.walk_anim_frame = 1 if d else 0
        else:
            self.player.walk_anim_frame = 0
            d = 0
        self.cam = (self.cam + d) % C.MAP_W_PX
        # 3. vertical physics
        if not self.player.update_vertical(self.level, inp, cam0):
            return None
        # 4. fire
        if self.player.want_fire(inp):
            b = self.player.fire(None)
            if b:
                self.bullets.fire(b['x'], b['y'], b['dx'],
                                  wy=b['y'] + self.player.vscroll)
                self.audio.play_sfx('pickup1')   # ROM shot SFX 0x86
        if self.player.fire_cooldown:
            self.player.fire_cooldown -= 1
        # 5. bullets
        self.bullets.update()
        self._bullet_vs_world()
        self.bullets.bullets = [b for b in self.bullets.bullets if not b.dead]
        # 6. bonus snail eyeballs (ROM 0x2CF2..0x2EBB) + denden contact
        # The shared fly-away chain reads the camera/vscroll for the 0x2D20
        # anchor and the HUD for the bar bite, so refresh them every frame
        # (exactly like PlayScene does for its DiceManager).
        self.eyeball_host.cam = self.cam
        self.eyeball_host.vscroll = self.player.vscroll
        self.eyeballs = [eb for eb in self.eyeballs if eb.state != Enemy.COLLECTED]
        for eb in self.eyeballs:
            eb.update(self.level)
        self._check_hazards()
        # 7. timer (BONUSROUND: faster drain, ROM 0x3951, divider 0xC037 = 0x30)
        self.hud.timer_frames -= 1
        if self.hud.timer_frames % 256 == 0:
            self.hud.timer_units = max(0, self.hud.timer_units - 1)
        # BONUSROUND: the TIME bar drains 1 px per 48 frames (ROM 0xC037 = 0x30),
        # faster than normal play's 128 frames/px.
        self.hud.bar_divider -= 1
        if self.hud.bar_divider <= 0:
            self.hud.bar_divider = C.BONUS_TICK_FRAMES_PER_PX
            if self.hud.bar_px > 0:
                self.hud.bar_px -= 1
        if self.hud.bar_px <= C.BONUS_BAR_EXHAUSTED_PX:
            # ROM l3955h: the bonus bar routine (the per-frame drain 0x3951
            # and the snail eyeball's bite 0x2EB8 both call it) jumps to the
            # tally 0x363A when the bar pointer 0xC044 reaches 0xC682 - the
            # SECOND of the seven cells - with (X & 7) == 0.  Six whole cells
            # (48 px) are eaten that way, so the bonus ends with ONE cell
            # (8 px) still on the bar; the first cell is never eaten.
            # Measured /tmp/br13: the last 0x86 frame has C044 = 0xC682 and
            # *(0xC044) = 0x68 = TIMER_X.
            self.c04f |= 1                       # ROM bit0: end bonus
            self.audio.play_sfx('0x93')           # ROM tally SFX 0x93
            self._start_tally()
            return None
        # 8. exit on 12 reveals
        if self.c04e >= C.BONUS_CHAIN_SLOTS:
            self.c04f |= 1
            self._start_tally()
            return None
        # animation timers advance in update(), not draw()
        self.player.update_anim()
        return None

    def _bullet_vs_world(self):
        """ROM 0x1BB2: bullet vs solid map tiles (walls + die faces).

        A bullet that hits a solid tile dies (type 0x0D, SFX 0x87).  If the
        solid tile belongs to an unshot die's face the die-shot hook fires
        (ROM 0x1C6C, armed only when C016 == 0x86).
        """
        for b in self.bullets.bullets:
            if b.dead:
                continue
            bcol = (int(b.x) + int(self.cam) + 2) // C.TILE % C.MAP_COLS
            brow = (int(b.wy) + 3) // C.TILE % (C.VSCROLL_WRAP // C.TILE)
            if not self.level.solid(bcol, brow):
                continue
            b.dead = True
            self.audio.play_sfx('0x87')           # ROM 0x1C10 impact SFX
            # BONUSROUND: die-shot hook 0x1C15/0x1C6C - check if the solid
            # tile is a die face cell (face tiles 0x84..0x98 have bit 7 set)
            for die in self.dice:
                if die.shot:
                    continue
                for (c, r) in die.face_cells():
                    if (c % C.MAP_COLS) == bcol % C.MAP_COLS and \
                            (r % C.MAP_ROWS) == brow % (C.VSCROLL_WRAP // C.TILE):
                        self._shoot_die(die.index)
                        break

    def _shoot_die(self, k):
        """ROM 0x3E3B: one shot breaks die k and reveals its hidden item."""
        die = self.dice[k]
        if die.shot:
            return
        die.shot = True
        self._erase_die(die)
        item = die.item
        if 1 <= item <= 6:
            # prize: push onto the chain slots (ROM 0xCE00[C04E] = item)
            self.chain.append(item)
            self.c04e += 1
            self._draw_icon(die)
            self.audio.play_sfx('0x88')           # ROM monster-hit SFX
            if self.c04e >= C.BONUS_CHAIN_SLOTS:
                self.c04f |= 1                     # ROM 0x3EAE: 12 -> end
        elif item == 7:
            # snail: spawn the shared eyeball bug (ROM 0x3E6D -> 0x3EFF ->
            # 0x3F5F -> 0x2D20).  It flies off through the same 0x10->0x16->
            # 0x1B->0x17->0x18 chain as a normal-play eyeball and nibbles the
            # TIME bar (measured /tmp/br11 f980-f1196).  No chain slot
            # (0xCE00 untouched).
            self.c04f |= 4                         # ROM 0x3E6D: bit2 special
            self.eyeballs.append(BonusEyeball(die, self.eyeball_host))
            self.audio.play_sfx('0x88')
        elif item == 8:
            # denden: spawn a live green denden (ROM type 0x19, lethal)
            self.c04f |= 4                         # ROM 0x3E51: bit2 special
            self.denden = [die.col * C.TILE + 6, die.row * C.TILE]
            self.audio.play_sfx('0x88')

    def _hazard_delta(self, pos):
        """(dx, dy) between a hazard sprite and the PLAYER, in screen pixels.

        Both are drawn at their map position minus the scroll, so the distance
        has to be measured sprite-to-sprite: the player is fixed at screen
        (120, 86) (ROM 0x1787-0x178C) and the world scrolls under it.  The
        previous test compared the hazard's screen position with the screen
        ORIGIN, which only ever fired when the hazard sat in the top-left
        corner - with the wrong full-width-wall map that happened by accident
        (the player fell off the start platform), which is why it went
        unnoticed.
        """
        dx = (pos[0] - self.cam) - self.player.x
        dx = abs(((dx + C.MAP_W_PX // 2) % C.MAP_W_PX) - C.MAP_W_PX // 2)
        dy = (pos[1] - self.player.vscroll) - self.player.y
        dy = abs(((dy + C.VSCROLL_WRAP // 2) % C.VSCROLL_WRAP)
                 - C.VSCROLL_WRAP // 2)
        return dx, dy

    def _check_hazards(self):
        """Contact with the live denden (item 8) kills the player (ROM 0x3F01
        -> 0x066B -> 0x3F2B).

        The snail's eyeball bug is HARMLESS, exactly like a normal-play
        eyeball: the shared 0x10..0x18 chain (0x2CF2/0x2DC1/0x2EFA/0x2E30/
        0x2E82) never calls the player-contact test 0x066B (measured shoot3
        has direct eyeball/player SAT overlap at f2196-2231 with C016 staying
        0x82), and the bonus uses the same handlers.  The eyeball's own state
        machine lives in BonusEyeball; this method only handles the denden.
        """
        if self.denden is not None:
            dx, dy = self._hazard_delta(self.denden)
            if dx < 14 and dy < 22:
                self._die(denden_contact=True)

    def _die(self, denden_contact=False):
        """Death in the bonus round (ROM 0x3F2B): C04F = 3 -> SPECIAL BONUS.

        Contact with the live denden (item 8) is the only death that earns the
        SPECIAL BONUS 120PTS message (ROM score-table index 17).
        """
        if self.death:
            return
        self.death = True
        self.c04f = 3                              # bit0 end + bit1 death
        if denden_contact:
            self.special_120 = True
            self.c04f |= 4                        # ROM 0x3E6D: bit2 special
            self.state.add_score(120)
        self.audio.play_sfx('death')
        self.mode = 'message'                      # show the snail message
        self.message_frame = 0

    # ------------------------------------------------------------- tally
    def _start_tally(self):
        """Compute the chain tally (ROM 0x36D3/0x386E/0x3768/0x378D)."""
        self._compute_tally()
        self.mode = 'tally'
        self.tally_frame = 0

    def _compute_tally(self):
        """Scan the chain slots and compute per-item / total points."""
        if self.c04f & 2:
            # Death (ROM 0x363A tally entry): 0x369E tests bit1 of C04F and
            # jumps straight to the 0x37D3 SPECIAL BONUS screen, so the
            # 0x36D3 chain scan is NEVER reached - the revealed prizes are
            # not scored at all.  The message screen adds only score-table
            # index 17 (BCD 12 -> 120PTS) to the total (0x37FB/0x3800) and
            # to the score (0x3836/0x3848).  Measured /tmp/br7 (forced
            # denden contact): chain [2], C04E=1 -> C055..C05A stay 00 and
            # C05B..D = BCD 12 (=120); the engine previously scored the
            # chain too (e.g. 1000 + 120).  The 120 has already been added
            # to the score exactly once in _die() (the ROM adds it at the
            # end of the message screen), so nothing is added here.
            self.total = C.BONUS_SCORE_TABLE[17]
            self.special_120 = True
            self.perfect = False                    # bit3 is only set by the
            self.per_item = [0] * 6                 # 0x36D3 scan (0x3704)
            return
        counts = [0] * 6                           # ROM 0xC055..0xC05A
        i = 0
        while i < len(self.chain):
            item = self.chain[i]
            if i + 1 < len(self.chain) and self.chain[i + 1] == item:
                counts[item - 1] = 3               # pair: assigned 3, skip next
                i += 2
            else:
                counts[item - 1] += 1              # solo
                i += 1
        self.perfect = bool(self.chain) and all(c == 3 for c in counts)
        if self.perfect:
            self.c04f |= 8                         # ROM 0x36F9: perfect flag
        self.per_item = []
        self.total = 0
        for e, c in enumerate(counts):
            if c == 0:
                self.per_item.append(0)
                continue
            L = 0x11 + 3 * e + c                   # ROM sub_386E
            pts = C.BONUS_SCORE_TABLE.get(L, 0)    # BONUSROUND
            self.per_item.append(pts)
            self.total += pts
        if self.c04f & 2:                          # death -> SPECIAL BONUS 120
            self.total += C.BONUS_SCORE_TABLE[17]  # BONUSROUND
            self.special_120 = True
        if self.perfect and not (self.c04f & 2):   # PERFECT BONUS 1,000,000
            self.total += C.BONUS_SCORE_TABLE[16]  # BONUSROUND
        # add to the score exactly once (ROM 0x378D)
        if self.total:
            gained, extra = self.state.add_score(self.total)
            if extra:
                self.audio.play_sfx('extra_life')

    def _update_message(self, inp):
        """The snail/death message screen (ROM 0x37D3)."""
        self.message_frame += 1
        if self.message_frame == 1:
            self.audio.play_sfx('0x93')            # ROM tally SFX 0x93
        if self.message_frame >= C.BONUS_MESSAGE_FRAMES or inp.pressed('start'):
            if self.c04f & 2:
                # ROM death flow: the 0x37D3 screen prints the total
                # (0x3806) and rolls the score up (sub_35F2) and goes
                # straight to the next round (0x37CD: C016 = 3).  The 120
                # was added to the score exactly once in _die() (the ROM
                # adds it at 0x3848, after this screen), so nothing is
                # re-added here and no per-item "BONUS GAME" screen is
                # shown (author screenshot bonus_special_120.png).
                self._compute_tally()          # total = the 120 only
                return self._next_round()
            self._start_tally()
        return None

    def _update_tally(self, inp):
        """Tally screen -> next round (ROM 0x37CD: C016 = 3).

        The bonus points were added to the score exactly once during the
        tally itself (ROM 0x378D), so the round tally screen
        (TIME/ENEMIES/SPECIAL/TOTAL) is NOT shown here and nothing is
        re-added - the game goes straight to the next round, just like the
        ROM (measured /tmp/br8: score C010..C012 = 31800 after the tally,
        then C016 = 3).
        """
        self.tally_frame += 1
        if self.tally_frame >= C.BONUS_TALLY_FRAMES or inp.pressed('start'):
            return self._next_round()
        return None

    def _next_round(self):
        """Advance to the next round (ROM 0x37CD: C016 = 3).

        The bonus round is entered on a round-N clear with the round number
        still at N (PlayScene.clearing returns 'bonusround' before the
        round is incremented), so the next play round is N+1.  The score
        was added exactly once during the tally (0x378D) / the SPECIAL
        BONUS 120 (0x3848), so no second tally screen is shown and nothing
        is re-added.
        """
        self.state.round += 1
        if self.state.round > C.ROUNDS_MAX:
            self.state.game_over = True
            return 'gameover'
        return 'intro'

    # ---------------------------------------------------------------- draw
    def draw(self, surf):
        if self.mode in ('message', 'tally'):
            self._draw_message_screen(surf)
            return
        bg, spr = self.pal
        # world blits at (-cam, -vscroll) with wrap on both axes (torus)
        x0 = -int(self.cam) % C.MAP_W_PX
        y0 = -(int(self.player.vscroll) % C.VSCROLL_WRAP)
        for dx in (0, -C.MAP_W_PX):
            for dy in (0, C.VSCROLL_WRAP):
                surf.blit(self.level_surface, (x0 + dx, y0 + dy))
        # denden / eyeball hazards
        if self.denden is not None:
            dx = (self.denden[0] - self.cam) % C.MAP_W_PX
            dy = (self.denden[1] - self.player.vscroll) % C.VSCROLL_WRAP
            # ROM SAT slots 27-31: 16x16 (2x2 patterns 50 51 / 52 53) at the
            # same X/Y, sprite base 0 (R6 = 0xFB).  /tmp/br7/f01048-f01080.
            img = atlas.sprite_block(C.BONUS_DENDEN_PATTERNS, spr)
            surf.blit(img, (dx, dy + 1))
        if self.eyeballs:
            for eb in self.eyeballs:
                ex, ey = eb.screen_pos(self.cam, self.player.vscroll)
                # ROM /tmp/br11: the snail's eyeball bug is a single 8x8 SAT
                # sprite, not a background tile.  The shared eyeball object
                # animates the two ROM frames 0x0C / 0x0D (the script table at
                # ROM 0x2DBF, advanced every 5 frames by sub_061C); the bonus
                # reveal was measured in phase 0x0D (br11 f01000) and 0x0C
                # (f01005).  The one-frame 0x1A spawn state keeps the first
                # measured phase.
                pat = eb._eb_pat if eb.state == eb.EYEBALL \
                    else C.BONUS_EYEBALL_PATTERN
                surf.blit(atlas.sprite_pattern(pat, spr), (ex, ey + 1))
        # player + bullets
        self.player.draw(surf, spr)
        self.bullets.draw(surf, spr)
        # HUD + TIME bar
        self.hud.draw(surf, self.pal)
        self.hud.draw_time(surf, spr)

    def _draw_message_screen(self, surf):
        """The tally / SPECIAL BONUS screens (ROM 0x37D3, state 6 tally).

        Every coordinate below is the ROM nametable position (col*8, row*8)
        measured in the emulator frames /tmp/br8/f01200-f01300 (normal tally,
        chain [1,1,2,3,4,5,6,2,2,3,1,6] -> BONUS 31800) and /tmp/br7/f01496
        (SPECIAL BONUS after a denden death), plus /tmp/tp/f01321 (PERFECT
        BONUS).  Both screens use the 'bonus_tally' CRAM state measured from
        the same frames: backdrop CRAM[0] = 0x35 (blue), white text CRAM[2] =
        0x3f, and the ROM parks the TIME bar + player sprites at SAT Y = 0xE0
        (off screen), so no sprites are drawn here either.
        """
        bg, spr = self.app.palette('bonus_tally')
        surf.fill(bg[0])
        self._draw_bonus_hud(surf, bg)
        if self.mode == 'message':
            self._draw_special_bonus(surf, bg, spr)
            return
        # tally: 2 columns x 3 rows of 16x16 icons + right-aligned per-item
        # values, then the BONUS / PERFECT BONUS total.  Item e goes to column
        # e%2 and row e//2 (ROM: item 1,3,5 down the left, 2,4,6 down the
        # right), NOT left column first.
        for e in range(6):
            col, row = e % 2, e // 2
            x_icon = C.BONUS_TALLY_ICON_X[col]
            y_icon = C.BONUS_TALLY_ICON_Y[row]
            icon = C.BONUS_ITEM_ICONS.get(e + 1)   # BONUSROUND
            if icon:
                for i, t in enumerate(icon):
                    surf.blit(atlas.bg_tile(C.NAMETABLE_TILE_BASE | t, bg,
                                            bank=atlas.BG_BANK_BONUS),
                              (x_icon + (i % 2) * 8, y_icon + (i // 2) * 8))
            atlas.text_right(surf, '%d' % self.per_item[e],
                             C.BONUS_TALLY_SCORE_RIGHT[col], y_icon + 8, bg,
                             color=C.BONUS_TALLY_INK)
        if self.perfect:
            atlas.text(surf, 'PERFECT BONUS', C.BONUS_PERFECT_LABEL_X,
                       C.BONUS_TOTAL_Y, bg, color=C.BONUS_TALLY_INK)
            atlas.text_right(surf, '%d' % self.total,
                             C.BONUS_PERFECT_TOTAL_RIGHT, C.BONUS_TOTAL_Y, bg,
                             color=C.BONUS_TALLY_INK)
        else:
            atlas.text(surf, 'BONUS', C.BONUS_TALLY_LABEL_X, C.BONUS_TOTAL_Y,
                       bg, color=C.BONUS_TALLY_INK)
            atlas.text_right(surf, '%d' % self.total,
                             C.BONUS_TALLY_TOTAL_RIGHT, C.BONUS_TOTAL_Y, bg,
                             color=C.BONUS_TALLY_INK)

    def _draw_bonus_hud(self, surf, bg):
        """TOP / 1UP + scores, exactly as the ROM tally/message screens.

        The bonus screens are the only ones that print the HUD with the BG
        font: "TOP" at (16,8) with the score right-aligned at x=80 on the row
        below (y=24), "1UP" at (16,48) with its score at y=64.  The score is
        the post-tally value (the ROM rolls it up during the screen; the
        remake shows the final value immediately).
        """
        score = '%d' % self.state.score
        for label, y in (('TOP', C.BONUS_HUD_TOP_Y),
                         ('1UP', C.BONUS_HUD_1UP_Y)):
            atlas.text(surf, label, C.BONUS_HUD_LABEL_X, y, bg,
                       color=C.BONUS_TALLY_INK)
            atlas.text_right(surf, score, C.BONUS_HUD_SCORE_RIGHT, y + 16, bg,
                             color=C.BONUS_TALLY_INK)

    def _draw_special_bonus(self, surf, bg, spr):
        """The 0x37D3 SPECIAL BONUS (denden death) screen, /tmp/br7/f01496.

        snail icon at (16,112), CONGRATULATIONS! at (64,96),
        "SPECIAL BONUS" at (40,120) and the 120PTS. value at (184,120),
        "BUT DON"T TOUCH THE DENDEN!" at (24,160).  The ROM text uses a
        double quote for the apostrophe (ROM string 0x34B0).

        The snail icon is a 2x2 SPRITE block (nametable words 0x0877/0x0875/
        0x087B/0x0879: tile_info bit0 clear -> 8-bit tile index into the
        sprite pattern table at VRAM 0x77*32, bit3 set -> sprite palette).
        """
        surf.blit(atlas.sprite_block(C.BONUS_SPECIAL_ICON, spr),
                  (C.BONUS_SPECIAL_ICON_X, C.BONUS_SPECIAL_ICON_Y))
        for x, y, s in C.BONUS_SPECIAL_TEXT:
            atlas.text(surf, s, x, y, bg, color=C.BONUS_TALLY_INK)
