"""Teddy Boy - Modern Edition. Every tunable number in one place.

Sources are cited per constant:
  ROM 0x....   = byte/word at that address in "Teddy Boy (USA, Europe).sms"
  MEASURED     = derived from per-frame emulator dumps (/workspace/front2)
  SEEDED       = reverse-engineering agent's static analysis, unverified at
                 runtime; safe to tune (the rest of the engine reads only
                 these names, so a value can be swapped without touching code).
"""

# --------------------------------------------------------------- screen / map
# NATIVE_W/H, DEFAULT_SCALE and FPS are the single source of truth here;
# config.py re-exports them (config.NATIVE_W etc. keep working).
NATIVE_W, NATIVE_H = 256, 192            # SMS mode 4 active area
MAP_COLS, MAP_ROWS = 32, 28              # playfield tiles (torus, both axes)
TILE = 8                                 # px per tile
MAP_W_PX = MAP_COLS * TILE               # 256
MAP_H_PX = MAP_ROWS * TILE               # 224
# MEASURED: the ROM scrolls the playfield 16 px up (RAM 0xC023 / VDP reg 9 = 16
# during play) so the nametable's HUD rows 0-1 are hidden and the visible
# window is map rows 2..25.  All map<->screen Y conversion in this engine goes
# through VSCROLL_Y.
VSCROLL_Y = 16

# ------------------------------------------------------------------- camera
# MEASURED (e_walk_r / v1 runs, RAM 0xC024): camera advances +2,+1,+1,+1 px
# over 4 frames = 1.25 px/frame. It is a 4.4 fixed point accumulator driven
# by HORIZ_SPEED (ROM 0x2FC2 = 0x10 = 1.0 in that 4.4 notation, snapped with
# the `cp 0x20` window) but the observable behaviour is the period-4 pattern.
WALK_SPEED_NUM, WALK_SPEED_DEN = 5, 4    # MEASURED 5 px / 4 frames
# MEASURED per-frame camera deltas.  Player.walk no longer cycles this list:
# it derives the step from the ROM's 8.8 walk accumulator (RAM 0xC213,
# +0x140 = 1.25 px per frame, ROM 0x1794-0x17F4), which reproduces the ROM
# byte-exactly - right +2,+1,+1,+1 (e_walk_r f700) and left -1,-1,-1,-2
# (e5_stand_left f500) - and keeps the phase across ground <-> air jumps.
WALK_FRACTION = [2, 1, 1, 1]
PLAYER_SCREEN_X = 120                    # MEASURED SAT slot 7..12 X = 120/128
PLAYER_W = 16                            # 2 sprite columns
PLAYER_H = 24                            # 3 sprite rows
# MEASURED: the ROM's collision box is 2 px taller than the sprite - the
# player rests at Y = platform_top - 26 (86 on the spawn platform whose top
# is at screen y=112), not 24.  Kept separate so it can be tuned.
PLAYER_COLLISION_H = 26
# MEASURED (e_walk_r / v1 runs): walking right stops dead at camera = 109 and
# walking left at camera = 51 (round 1).  With screen X locked at 120 that puts
# the leading collision edge at x+11 => the hit box is 12 px wide, not the
# full 16 px sprite.
PLAYER_COLLISION_W = 11

# ------------------------------------------------------------------ gravity
# ROM 0x2FFE = 0x08, ROM 0x3000 = 0xE0, ROM 0x2FC8 writes vertical velocity.
# The 4.4 fixed point values: 0x08 = 0.5 px/frame^2, cap 0xE0 = 14 px/frame.
GRAVITY_4_4 = 0x08                       # ROM 0x2FFE
TERMINAL_VELOCITY_4_4 = 0xE0             # ROM 0x3000
GRAVITY = GRAVITY_4_4 / 16.0             # 0.5 px/frame^2 (float form, engine
                                         # uses ints where possible)
TERMINAL_VELOCITY = TERMINAL_VELOCITY_4_4 / 16.0

# ------------------------------------------------------------------ jump
# The player is an object with a state machine (RAM 0xC200); the real jump
# trace is /workspace/jumpdyn/jump_trace.csv (run c1_b500, frame-exact):
#   f500 state 0->9, acc = 0xFD20 (-2.875 px/f); rise f501-f519 (vscroll
#   16->201 = 39 px up); apex-hold f520-f527 (8 frames, vscroll frozen at
#   201); fall f528-f547; landing f548 (state 9->8, vscroll back to 16).
#   Airtime 48 frames, apex height 39 px.  Frame-exact matching requires the
#   ROM's 8.8 fixed-point pipeline: acc += 0x20 each frame (AFTER the trigger
#   frame), then vscroll += floor(acc) (the integer/high byte of the signed
#   16-bit accumulator), mod 224.
# ROM 0x1A05 writes C214=0xFD, ROM 0x1A01 writes C215=0x20  ->  0xFD20
# signed 8.8 fixed point = -736/256 = -2.875 px/frame upward (init velocity).
JUMP_VELOCITY = -736 / 256.0             # ROM 0x1A05/0x1A01: 0xFD20
# ROM 0x1A32-0x1A3E adds 0x0020 to the velocity each frame.
JUMP_GRAVITY = 0x20 / 256.0              # ROM 0x1A32-0x1A3E: +0.125 px/frame^2
# ROM 0x1A20-0x1A2B: held C002 fall-clamp byte: default 5, Up (bit 0) 4,
# Down (bit 1) 6 px/frame - only engages on long falls (the normal jump's
# descent peaks at 3.5 px/f, measured byte-identical with Up/Down held).
FALL_CLAMP_DEFAULT = 5                   # ROM 0x1A20-0x1A2B
FALL_CLAMP_UP = 4                        # ROM 0x1A20-0x1A2B (Up = slow fall)
FALL_CLAMP_DOWN = 6                      # ROM 0x1A20-0x1A2B (Down = fast fall)
# ROM 0x183A: state 9 = jump/airborne; ROM 0x1AA2: landing selects state 8.
PLAYER_STATE_GROUNDED = 8                # ROM 0x1AA2 / grounded
PLAYER_STATE_JUMP = 9                    # ROM 0x183A / airborne (no double jump)
# ROM 0x1787-0x178C: grounded check C20B == 0x56 (86 screen px).
JUMP_GROUNDED_Y = 0x56                   # ROM 0x1787-0x178C
# Vertical world metrics.  The ROM's name table is 28 rows (224 px) = the
# full 28-row map (ROM 0xC800-0xCB7F); vertical scrolling wraps at 224 px
# (VDP reg 9 = RAM 0xC023; measured c5_walkL fall: vscroll free-runs
# 16 -> 201 -> ... -> 48 -> 80, wrapping mod 224).  This engine renders a
# 256x224 level surface from the 28-row map directly.
VSCROLL_WRAP = 224                       # 28 rows x 8 px (ROM name table)
PLAYER_SCREEN_Y = 86                     # ROM 0x1787: the anchored sprite Y
PLAYER_FEET_OFF = 26                     # sprite top + 26 = feet (collision box)
# ROM sub_0630 collision-cell columns.  The horizontal walk probe
# (sub_18a8h 0x607C/0x6083) uses the OUTER edges (124+cam) and (131+cam) mod
# 256 >> 3; every vertical probe uses the INSET edges (126+cam) and (129+cam)
# mod 256 >> 3:  support sub_186dh 0x707E/0x7081 (D=0x70), ceiling l1adch
# 0x5E7E/0x5E81 (D=0x5E), landing l1a60 0x6E7E/0x6E81 + 0x767E/0x7681
# (D=0x6E/0x76).  See Player.cell_solid / ceiling_probe / landing_probe /
# walk_col.

# ------------------------------------------------------- death float animation
# MEASURED (idle2 f747-f924, v1 f741-f920): Y -= 1,1,0 repeating = 0.625 px/f.
DEATH_FLOAT_NUM, DEATH_FLOAT_DEN = 5, 8  # MEASURED 5 px / 8 frames
DEATH_HIDDEN_FRAMES = 30                 # MEASURED: state 0xC026 0 for ~30f
                                         # before the float starts
DEATH_FLOAT_FRAMES = 180                 # MEASURED: float runs ~137f to Y=0,
                                         # then off-screen at ~f924 (~180f)
DEATH_POSE_FRAMES = 7                    # MEASURED (d_play f869-f1044, state
                                         # 0xC026=1): SAT slots 7-12 cycle
                                         # FLOAT_A -> FLOAT_B -> FLOAT_C every
                                         # 7 frames while the ghost rises
ROUND_CARD_FRAMES = 130                  # MEASURED: card visible ~130 frames

# ------------------------------------------------------------------- bullets
# MEASURED (j_early f460): slot 13 pattern 0x02, dx = -5 px/frame, 24 frames.
BULLET_SPEED = 5                         # MEASURED 5 px/frame
BULLET_LIFE = 24                         # MEASURED 24 frames (~120 px)
BULLET_PATTERN = 0x02                    # MEASURED sprite pattern 2
BULLET_SIZE = 8

# ----------------------------------------------------------------- timer bar
# MEASURED: 7 sprites, Y=176, X=104..152, patterns 5..11, rightmost cell
# shrinks 1 px per ~120 frames.  Full bar 56 px  =>  128 s per round.
TIMER_CELLS = 7
TIMER_Y = 176
TIMER_X = 104
TIMER_PATTERNS = list(range(5, 12))
# MEASURED frame-exact from the dice spec (ROM 0x1492 waits on the divider
# 0xC037, init/reload 0x80, then `dec (hl)`): the visible TIME bar drains
# exactly 1 px per 128 frames, regardless of eyeball bugs (measured px drops
# at f641/769/897/1030/... in dice/dyn/sess1 - identical with eyeballs alive).
# The earlier 120 was a coarser measurement (d_idle f660-f1080); the 0xC037
# divider value 0x80 = 128 is the frame-exact one.
TIMER_FRAMES_PER_PX = 128               # ROM 0xC037 divider (0x80) - MEASURED
TIMER_START_UNITS = 0x32                 # ROM 0x1E90: RAM 0xC030 starts at 50

# ------------------------------------------------------------------ dice
# DICE / hatch / shrink / eyeball-bug (dice_mechanic.md; sess1 + shoot1..3).
# Face tile groups by pip count (f1..f4 at (r+1,c+1),(r+1,c+2),(r+2,c+1),(r+2,c+2)).
# Each group is the ROM 3x3 block-art entry 0x529D + 9*pips (entity art table
# 0x0CEE = 0x529D,0x52A6,0x52AF,0x52B8,0x52C1,0x52CA,0x52D3): the 9 bytes are
# [07 08 09 / 0A f1 f2 / 0D f3 f4], so f1..f4 = art[4],art[5],art[7],art[8].
# All six pip groups exist in the ROM (5 pips = 0x52CA, 6 pips = 0x52D3) and the
# block-art index IS the record's pips nibble, so 5- and 6-pip dice show their
# own face groups - they are not aliased to the 3/4 groups.
DIE_FACE_TILES = {1: (0x84, 0x85, 0x86, 0x87),   # 0x52A6
                  2: (0x88, 0x89, 0x8A, 0x8B),   # 0x52AF
                  3: (0x8C, 0x8D, 0x8E, 0x8F),   # 0x52B8
                  4: (0x90, 0x91, 0x92, 0x8F),   # 0x52C1
                  5: (0x8C, 0x93, 0x94, 0x8F),   # 0x52CA
                  6: (0x95, 0x96, 0x97, 0x98)}   # 0x52D3
DIE_TICK_BUDGET_INIT = 8                 # ROM 0xC041 at round init (8 ticks in
                                         # the passive sess1 run: f671..f951)
DIE_TICK_FIRST_FRAMES = 30               # ROM 0xC042 init 0x1E (set at 0x1E8B)
DIE_TICK_PERIOD_FRAMES = 40              # ROM 0xC042 reload 0x28
DIE_EMERGE_FRAMES = 16                   # type 0x11 -> species (measured
                                         # f671 0x11 -> f687 species 5)
DIE_MONSTER_SLOTS = 8                    # ROM object records 4-11: the
                                         # free-slot scan (sub_07D3H) starts
                                         # at iy=0xC290 and adds 0x30 before
                                         # the first test, so it examines
                                         # 0xC2C0..0xC40F (8 slots).  The
                                         # scheduler invariant
                                         # budget + live == 8 guarantees a
                                         # free slot whenever a copy is
                                         # placed (see dice._tick).
# There is no shared "blob" pattern for the emerge/shrunk mini: descriptor
# 0x2016 gives every species its own 8x8 tile (SHRINK_PATTERNS, pose =
# species-1).  The old DIE_BLOB_PATTERN = 20 (= 0x14) constant was species 5's
# tile applied to all seven species and is gone.
EYEBALL_SPRITE_PATTERN = 0x0C             # 8x8 eyeball bug sprite, FIRST of the
                                           # two ROM animation frames (EYEBALL_
                                           # PATTERNS; measured shoot3 f2159
                                           # slot 51, f2164 = 0x0D).
                                           # The ROM object record stores VRAM
                                           # address 0x2DBF at +0x0C/0x0D; the
                                           # SAT builder resolves it to pattern 0x0C
                                           # (VRAM 0x180, sprite-pattern base 0x0000).
                                           # Pattern 0x0C is a circular eyeball
                                           # with a pupil - NOT a BG tile.
                                           # The manual's "takes bites out of
                                           # the timer" is REAL: the type-0x18
                                           # handler (0x2E82) calls the shared
                                           # bar routine 0x149B every 10 frames
                                           # while the eyeball sits on the bar
                                           # (see EYEBALL_S18_BITE_FRAMES).
                                           # Contact, however, is HARMLESS - the
                                           # eyeball handlers never call 0x066B.
SHRINK_LIFE_FIRST_FRAMES = 120           # ROM 0x1D init 0x78 (handler 0x1DC6)
SHRINK_LIFE_PHASE_FRAMES = 240           # ROM 0x1D reload 0xF0
SHRINK_LIFE_PHASES = 4                   # ROM 0x16 init 4  => 120+3*240 = 840f
SHRUNK_SPEED_8_8 = 0x200                 # ROM 0x1D69 velocity +-0x200 = +-2 px/f

# ------------------------------------------------- eyeball fly-away state chain
# ROM handlers: type 0x10 -> 0x2CF2, 0x16 -> 0x2DC1, 0x1B -> 0x2EFA,
# 0x17 -> 0x2E30, 0x18 -> 0x2E82, despawn -> 0x2EBB, plus the shared body
# sub_0471h -> sub_049dh (Y) + sub_053dh (X) and the shared TIME-bar routine
# 0x149B.  Every rule below is the ROM's, re-verified frame-exact against the
# five native episodes (shoot3 k10/k9/k4/k8 and the bonus /tmp/br11 snail) -
# see tools/test_eyeball_animation.py and evidence/eyeball_animation_trace.json.
#
#   type 0x10  phase (+0x16) frames.  The phase is decremented FIRST and the
#               frame on which it reaches 0 promotes to 0x16 WITHOUT moving,
#               so the state contributes `phase` frames but only `phase-1`
#               steps.  The first frame is the 0x2D20 init: it re-anchors the
#               object to its SAT bytes and derives the velocity from the
#               screen position vs the screen centre (0x80, 0x80):
#               phase = max(|dx|,|dy|)/2, the dominant axis gets +-0x0200 and
#               the minor axis (minor<<8)//(major/2) (the ROM's 17-step
#               restoring division sub_03EEh).
#   type 0x16  1+ frames that DO move (with the 0x10 velocity) while the
#               handler samples the LIVE bar edge into +0x19 and decelerates
#               vx/vy toward it by 0x20 per frame; it promotes to 0x1B (0x1C
#               when vx < 0).
#   type 0x1B  1+ moving frames; promotes to 0x17 when the two axis quotients
#               (velocity / distance to the target) agree, otherwise nudges
#               the slower axis by 0x20.
#   type 0x17  1 init frame (the 0x2D64/0x2D90 derivation again, this time
#               against +0x19 and the bar row 0xB0, so the descent velocity is
#               TARGET-DERIVED - it is 0x00D3 in shoot3 k10/k9, 0x00C8 in k4,
#               0x004B in k8 and 0x0137 in the bonus episode) + `phase` frames,
#               the last of which promotes to 0x18 without moving.  Its
#               per-frame vy register carries the ROM's 0x2E4E quirk: both
#               halves are the vy high byte, so vy = 0x0200 moves 0x0202.
#   type 0x18  1 init frame (X = *(0xC044)+8 = the LIVE bar edge, Y = 0xB0,
#               phase = (min(C048,8)+1)/2+1, or 0x10 on the bonus branch
#               0x2ED8) + bite frames: +0x1D counts 0x0A down, each expiry
#               decrements the bite phase and (unless it hit 0 -> despawn
#               0x2EBB) reloads and calls 0x149B, moving X by the one-shot
#               C028 = 0xFF00 (1 px left, with the bar edge).
#
# Total 104 frames (shoot3 k10 f2159 -> f2262).
EYEBALL_LIFE_FRAMES = 104                # MEASURED 2159 -> 2262 (0x2CF2 chain)

# State-chain durations (frames within each type, measured shoot3 k10)
EYEBALL_S10_FRAMES = 46                  # type 0x10: initial fly-away
EYEBALL_S16_FRAMES = 1                   # type 0x16: aim (it DOES move)
EYEBALL_S1B_FRAMES = 1                   # type 0x1B: homing (it moves)
EYEBALL_S17_FRAMES = 24                  # type 0x17: steeper descent
EYEBALL_S18_FRAMES = 31                  # type 0x18: arrive at bar, bite, despawn
EYEBALL_S18_BITE_FRAMES = 10             # ROM 0x2E98: +0x1D reload 0x0A -> one
                                         # TIME-bar bite every 10 frames
# (The BONUS ROUND's fixed type-0x18 bite phase 0x10 - ROM 0x2ED8, game state
# 0xC016 == 0x86 - lives in game/dice.py: DiceManager.to_eyeball(bonus=True)
# sets the manager's bonus_round flag and DiceMonster._init_eyeball_bite takes
# the 0x2ED8 branch there.  Measured /tmp/br11: C047 stays 00 through the whole
# bonus eyeball life and wraps to 0xFF at the 0x2EBB despawn.)

# State-chain velocities (8.8 fixed-point, ROM object +0x12/0x13 vx, +0x14/0x15 vy)
EYEBALL_S10_VX = 0x0200                  # 2.0 px/f (the dominant axis of 0x2D20)
EYEBALL_S10_VY = 0x0148                  # 1.28125 px/f (k10's minor axis)
EYEBALL_S17_VX = 0x00D3                  # 0.824 px/f - k10/k9 only; the real
                                         # value is derived from the target
EYEBALL_S17_VY = 0x0200                  # 2.0 px/f (the ROM moves 0x0202)
EYEBALL_S18_VX = 0x00D3                  # 0.824 px/f (slides left along bar)
EYEBALL_S18_VY = 0x0200                  # 2.0 px/f (reaches bar Y=176)

# Timer bar Y where the eyeball arrives and slides (ROM TIME bar at Y=176)
EYEBALL_BAR_Y = TIMER_Y                  # 176

# ---- eyeball sprite animation (ROM sub_057fh / 0x05EB) ---------------------
# The eyeball's 3-byte script at ROM 0x2DBC is 01 01 02: +0x0E = tiles per
# row, +0x0F = rows, +0x03 = anim frames.  After the script load the pattern
# table pointer (+0x0C/+0x0D) advances to 0x2DBF, i.e. straight into the
# type-0x16 handler's code bytes, so the two animation frames are the ROM
# bytes 0x0C and 0x0D (measured shoot3 slot 51: f2159 pat 0x0C, f2164 0x0D,
# alternating every 5 frames = +0x05/+0x06 reload).
EYEBALL_SCRIPT = (0x01, 0x01, 0x02)
EYEBALL_PATTERNS = (0x0C, 0x0D)
EYEBALL_ANIM_RELOAD = 5                  # ROM +0x05/+0x06 (sub_061C reload)
EYEBALL_BAR_PTR_MIN = 0x82               # ROM 0x2EA3/0x2EA6: no bite when
                                         # the bar pointer's low byte == 0x82

TIMER_UNIT_INIT = 0x32                   # ROM 0xC030 reload 0x32 per collect
                                          # (0x1E90); 0xC031 counts expiries
DICE_SHOOT_SCORE = 10                    # manual p.8: shooting a monster
DICE_COLLECT_SCORE = 200                  # manual p.8: miniature contact


# ------------------------------------------------------------- player animation
# The player 2x3 block is driven by the ROM's per-object animation script at
# 0x1909 (object 0xC200; the script pointer is loaded by the state-8 init
# 0x19AF-0x19B3 and the state-9 init 0x1A1B):
#   header [2, 3, 2] = 2 columns x 3 rows, facing stride 2, then four blocks
#   of six pattern numbers:
#     block 0 = (21,23,25,27,29,31)  standing, facing left
#     block 1 = (33,35,37,39,41,43)  running,  facing left
#     block 2 = (24,22,28,26,32,30)  standing, facing right
#     block 3 = (36,34,40,38,44,42)  running,  facing right
#   The block written to the SAT is ix+4 + 2*ix+7 (ix+4 = pose 0/1, ix+7 =
#   facing 0/1; l05ebh 0x05EB).  The pose byte ix+4 and the frame counter
#   ix+5 are the animation state; sub_057fh (0x057F) dispatches on the low
#   two bits of ix+2:
#     0 = hold      (state 0 standing: pose frozen)
#     1 = walk      (ix+5 counts down every frame; at 0 ix+4 toggles and
#                    ix+5 reloads from ix+6 = 3, 0x061C/0x05D6)
#     3 = airborne  (states 9/10: l1b14h 0x1B22/0x1B26 forces ix+2 = 3 and
#                    ix+4 = 1 EVERY frame, so the RUNNING pose is frozen for
#                    the whole jump and fall)
# MEASURED (front2 dumps /workspace/jumpdyn/runs): the walk pose toggles every
# 3 frames (walk_b f448-f459: A f448-450, B f451-453, A f454-456, B f457-459;
# object ix+5 = 3,2,1,3,...), not every 4.
ANIM_CYCLE = 4                           # ROM 0x306A (0xC071 ticks 0..3)
WALK_ANIM_INTERVAL = 3                   # MEASURED: walk pose toggles every 3
                                         # frames (ROM ix+5 reload 3)
IDLE_ANIM_INTERVAL = 8                   # MEASURED: idle pose swaps ~8 frames
# ROM ix+0x06: the animation counter reload (state-8 init 0x198D writes 3).
POSE_TIMER_RELOAD = 3
# ROM ix+0x04 pose byte: 0 = standing block, 1 = running block (l1b14h).
POSE_STANDING = 0
POSE_RUNNING = 1

# Player sprite pattern blocks (MEASURED from SAT slots 7-12, 2x3 of 8x8).
# Order: top-left, top-right, mid-left, mid-right, low-left, low-right.
PLAYER_PATTERNS_IDLE_A = (33, 35, 37, 39, 41, 43)
PLAYER_PATTERNS_IDLE_B = (21, 23, 25, 27, 29, 31)
PLAYER_PATTERNS_WALK_A = (24, 22, 28, 26, 32, 30)
PLAYER_PATTERNS_WALK_B = (36, 34, 40, 38, 44, 42)
PLAYER_PATTERNS_FLOAT_A = (21, 22, 23, 24, 25, 26)
PLAYER_PATTERNS_FLOAT_B = (27, 28, 29, 30, 31, 32)
PLAYER_PATTERNS_FLOAT_C = (33, 34, 35, 36, 37, 38)
# Death float poses (SAT slots 7-12 while 0xC026 = 1).  At the hidden->float
# transition the ROM REWRITES VRAM sprite patterns 21-38 with the white ghost
# art (measured d_play f00868: VRAM 21-38 change, patterns use only palette
# index 4 = white; the pre-rewrite walk art is what patterns 21-38 hold during
# play).  These tuples name the rewritten patterns; atlas.death_pattern()
# resolves them to the ghost copies (atlas indices 77-94, pixel-identical to
# the float-time emulator VRAM).
# Enemy blocks (MEASURED from SAT slots 13+/51+ in d_play, 2x3 of 8x8, same
# TL,TR,ML,MR,LL,LR order as the player).  Walk frame B is the player's walk
# frame A shifted by +0x2F (24,22,28,26,32,30 -> 71,69,75,73,79,77); walk
# frame A is the player's walk frame B shifted by +0x17
# (36,34,40,38,44,42 -> 59,57,63,61,67,65).  Both orders were read straight
# off the sprite attribute table (d_play/f00618 = frame A, f00628 = frame B)
# and are pixel-identical to the emulator VRAM.  NOTE: the live species-5
# draw path now reads the per-round 0xD328 script through atlas.enemy_block,
# so these two tuples are a documented round-1 reference only (see
# SPECIES5_PATTERNS_A/B below), not used for drawing.  The species-5 artwork
# is identical in every round; only the script's VRAM numbers move.
ENEMY_PATTERN_OFFSET = 0x2F
ENEMY_WALK_A = (59, 57, 63, 61, 67, 65)
ENEMY_WALK_B = (71, 69, 75, 73, 79, 77)

# ------------------------------------------------------------------- enemies
# SEEDED until the behaviour table lands: patrol AI values. Every one of these
# is also flagged in enemy.py so a future table can replace it wholesale.
ENEMY_SPEED_4_4 = 0x10                   # SEEDED (same 4.4 fixed point as walk)
ENEMY_SPEED = ENEMY_SPEED_4_4 / 16.0     # 1.0 px/frame
ENEMY_SPEED_8_8 = 0x0100                 # ROM state-5 walker VX (1.0 px/frame)
ENEMY_FALL_SPEED_4_4 = 0x50              # SEEDED from decomp 0x1BB2 (0x0500)
ENEMY_TURN_ON_WALL = True                # SEEDED (wall bounce, bit 1 flags)
ENEMY_SHRINK_FRAMES = 16                 # SEEDED: shrink animation length
ENEMY_COLLECT_SCORE = 100                # SEEDED (points per collected enemy)
ENEMY_SHOOT_SCORE = 50                   # SEEDED (points per shrinking hit)
ENEMY_PATROL = 'platform'                # species-5 walker (ROM 0x2020)

# ------------------------------------------------- enemy jump (ROM state 5, l2020h)
# VERIFIED by two independent emulator captures (front2 + real ROM):
#   /tmp/enemy_trace3 obj4 f699 (wall jump, wrow=1, vy0=-1056 at x=222,y=103)
#   /tmp/enemy_jump1  (2500 frames, many episodes: wrow 5/3/1)
# Enemies NEVER leave object state 5 while jumping: "airborne" is bit 7 of the
# flags byte (ix+0x17), the vertical velocity is the 8.8 accumulator at
# ix+0x14/0x15, and the trigger probe counter is ix+0x18.  (The previous
# report's "state 11/10 enemy jump" was a misread: states 8-11 are PLAYER
# states -- handlers 0x197D/0x19F2/0x1B3B/0x1B56; no enemy slot ever uses them
# in either trace.  0xFE80 is the shot-handler knock-up at ROM 0x1D12, and
# 0xFFD2 occurs nowhere in ROM or RAM.)
# Trigger (handler l2094h/l2123h, confirmed against the map in both traces):
#   * ground probes at (X+5, feet) and (X+10, feet), feet = Y + 0x17 + 4 = Y+27:
#     if either is free -> ledge hop, probe counter b=5
#   * else the leading edge X + (dir?+18:-2) is walked down rows Y+16, Y+24,
#     Y+32 (l20d3h): a solid cell at Y+16 or Y+24 -> l2123h, which probes
#     upward rows Y+16, Y+8, Y+0, Y-8 with counters b=4,3,2,1 -- the first
#     OPEN row jumps with table[b-1], all four solid -> turn (l206ah); solid
#     only at Y+32 -> plain walk (ground ahead); nothing solid -> hop b=5.
# Object record layout used below (stride 0x30 at RAM 0xC200; walkers are
# objects 4-11): ix+0x08/0x09 X 8.8, ix+0x0a/0x0b Y 8.8, ix+0x12/0x13 vx (8.8,
# big-endian pair), ix+0x14/0x15 vy (8.8, big-endian), ix+0x17 flags (bit0 dir,
# bit1 falling, bit2 no ceiling bounce, bit4 re-jump, bit6 wall hit, bit7
# airborne), ix+0x18 trigger counter b, ix+0x19 Y at take-off, ix+0x1a = 5 /
# ix+0x1e = 10 probe column offsets, ix+0x1c = 0x17 body height.
# Initial vy table at ROM 0x2119 (8.8 fixed point, negative = up), indexed b-1:
ENEMY_JUMP_VY_TABLE_8_8 = (-1056, -960, -832, -704, -496)   # 0xFBE0..0xFE10
# Physics (l1ef4h + sub_0471h), verified frame-by-frame over 5 480 airborne
# frames of /tmp/enemy_jump1 and 2 272 of /tmp/enemy_trace3: vy += 0x30 per
# frame (8.8); while falling vy >= 0x500 is no longer STORED but still moves
# the object; every probe samples the PRE-integration Y (l1ef4h runs before the
# position update in sub_0471h) and the movement is clamped instead of the
# position being corrected afterwards:
#   rising  -> body row Y+9 at X+5 / X+10 solid: movement 0, vy 0 (bit2 is
#              always set for walkers, so no -vy ceiling bounce).  This is the
#              one-frame vy=0 bump seen at every apex next to a wall/ceiling.
#   falling -> feet row Y+23 at X+5 / X+10 solid: movement 0, land;
#              else feet+8 solid: movement clamped to 7-((Y+23+1)&7) when that
#              is < vy_high+1, and land.
#   always  -> airborne wall probe rows Y+9, Y+17, Y+25 at X+3 (dir 0) / X+12
#              (dir 1): solid -> no horizontal step this frame (bit6).
# vx is NOT changed by the jump: x keeps advancing at the walk speed (1 px/f)
# for the whole arc; the jump frame itself does not move (l20f0h zeroes the
# movement pointer).  Landing: the next frame l2060h turns the enemy around
# when (Z80 R & 3) == 0 -- 1 in 4, measured 37/203 in /tmp/enemy_jump1 -- else
# re-jumps with the same b when bit4 is set (bit6 hit + landed on the take-off
# Y).
ENEMY_JUMP_GRAVITY_8_8 = 0x30                 # l1ef4h: +0.1875 px/f^2 in 8.8
ENEMY_JUMP_TERMINAL_VY_8_8 = 0x500            # l1f12h: stop storing vy at 5 px/f
ENEMY_BODY_H_PX = 0x17                        # ix+0x1c body height (23 px)
ENEMY_FEET_PROBE_OFF = 27                     # ground probe row = wy + 0x17 + 4
ENEMY_GROUND_PROBE_COLS = (5, 10)             # l2094h ground probes at X+5, X+10
ENEMY_WALL_LEAD = (18, -2)                    # grounded wall probe col X+18 / X-2
ENEMY_WALL_ROW_DOWN = (16, 24, 32)            # l20d3h leading-edge rows
ENEMY_WALL_ROW_UP = (16, 8, 0, -8)            # l2123h rows probed upward, b=4,3,2,1
ENEMY_FLIGHT_CEIL_OFF = 9                     # l1fcch `ld b,9` rising body row
ENEMY_PROBE_COL_A = 5                         # ix+0x1A default probe column A
ENEMY_PROBE_COL_B = 10                        # ix+0x1E default probe column B
ENEMY_FLIGHT_PROBE_COLS = (5, 10)             # ix+0x1a / ix+0x1e probe columns
ENEMY_FLIGHT_SNAP_OFF = 8                     # second falling probe row = feet+8
ENEMY_FLIGHT_WALL_LEAD = (12, 3)              # l1f8a airborne lead X+12 / X+3
ENEMY_FLIGHT_WALL_ROWS = (9, 17, 25)          # l1fabh airborne wall probe rows
ENEMY_LAND_TURN_ODDS = 4                      # l2064h `ld a,r; and 3`: 1 in 4

# --------------------------------------------------- enemy species dispatch
# Post-emerge dispatch follows ROM OBJECT_JUMPTABLE (0x1945): a hatched
# walker's object state IS its species (0x1D39 copies +0x11 into +0x00), so
# state 1..7 selects handlers 0x28BE/0x2367/0x2198/0x25A2/0x2020/0x2285/0x2424.
# Species 8 remaps to 7 at hatch (ROM 0x07B0).  All seven species 1..7 are
# implemented and the dispatch table has a handler for each, so there is no
# longer an unimplemented-species fallback to the species-5 walker.  An
# invalid species value is rejected by Enemy.__init__ instead of silently
# moving as species 5.
SPECIES_HANDLERS = {
    1: 'species1',          # ROM 0x28BE terrain-following slider (implemented)
    2: 'species2',          # ROM 0x2367 continuous arc/bounce mover (implemented)
    3: 'species3',          # ROM 0x2198 slow hopper (implemented)
    4: 'species4',          # ROM 0x25A2 slow ground walker (implemented)
    5: 'species5',          # ROM 0x2020 walker (implemented, exact)
    6: 'species6',          # ROM 0x2285 continuous arc/bounce mover (implemented)
    7: 'species7',          # ROM 0x2424 group-coordinated jumper (implemented)
}
SPECIES_MIN, SPECIES_MAX = 1, 7
SPECIES_REMAP = {8: 7}      # ROM 0x07B0: die species 8 hatches as 7

# Sprite geometry per species (ROM sub_04BBH: object+0x0F rows x 2 cols).
# Species 5 is the only 2x3 (16x24) walker; 1-4/6/7 are 2x2 (16x16).
SPECIES_SPRITE_ROWS = {1: 2, 2: 2, 3: 2, 4: 2, 5: 3, 6: 2, 7: 2}

# ------------------------------------------------------- species 3 (0x2198)
# Slow hopper.  Init 0x2250: +0x1C = 0x10, ANIM_TIMER/RELOAD = 0x12, script
# 0xD2EA, ANIM_MODE = 5, FLAGS3 |= 4 (no ceiling bounce), VX = +-0x0080
# (0.5 px/frame, big-endian pair written at 0x2273/0x2277 or 0x227C/0x2280).
SPECIES3_VX_8_8 = 0x0080        # ROM 0x2273/0x2277: +-0x0080 = +-0.5 px/frame
SPECIES3_BODY_H = 0x10          # ROM 0x2250: +0x1C = 0x10 (collision height)
SPECIES3_ANIM_TIMER = 0x12      # ROM 0x2254/0x2258: ANIM_TIMER/RELOAD = 18
SPECIES3_SCRIPT = 0xD2EA        # ROM 0x225C/0x2260: sprite script pointer
SPECIES3_PROBE_ROW = 0x12       # ROM 0x21F9/0x2202: probe row offset Y+0x12
SPECIES3_PROBE_COL_A = 0x04     # ROM 0x21F9: first probe column X+4
SPECIES3_PROBE_COL_B = 0x0C     # ROM 0x2202: second probe column X+0x0C
SPECIES3_HIT_POSES = (2, 3, 4, 4)   # ROM 0x224C table, index (TIMER16-1)>>1
SPECIES3_HIT_TIMER_B = 0x28     # ROM 0x223F: TIMER_B = 40 after a hit
SPECIES3_HIT_ANIM_TIMER = 5     # ROM 0x2247: ANIM_TIMER = 5
SPECIES3_HIT_ANIM_RELOAD = 1    # ROM 0x2243: ANIM_RELOAD = 1
SPECIES3_HIT_SHRINK_AT = 8      # ROM 0x222C/0x222E: TIMER16 == 8 -> shrink
# Round-11 species-3 walk VRAM numbers, kept as a documented reference for the
# evidence crop (evidence/species_frames/sp3_r11_f00780.png) and the
# per-round-placement test.  The live draw path reads the per-round 0xD2EA
# script through atlas.species3_poses instead, so these numbers are NOT used
# for drawing: the same script (and the same artwork) is placed at 0x9E.. in
# round 10 and 0x93.. in round 20 - only the numeric VRAM layout differs, the
# species-3 pixels are identical in every round - and the old (2, *) hit
# entries here (0x40..) were species-7 art, not the script's poses 2/3/4.
SPECIES3_PATTERNS = {
    (0, 0): (0x48, 0x4A, 0x4C, 0x4E),   # walk A, facing left  (round 11)
    (0, 1): (0x4B, 0x49, 0x4F, 0x4D),   # walk A, facing right (round 11)
    (1, 0): (0x50, 0x52, 0x54, 0x56),   # walk B, facing left  (round 11)
    (1, 1): (0x53, 0x51, 0x57, 0x55),   # walk B, facing right (round 11)
    (2, 0): (0x40, 0x42, 0x44, 0x46),   # round-11 species-7 art (legacy)
    (2, 1): (0x43, 0x41, 0x47, 0x45),   # round-11 species-7 art (legacy)
}
# Species 5 round-1 variant (kept as a documented reference only).  The live
# draw path now reads the per-round 0xD328 script through atlas.enemy_block, so
# these tuples are no longer used for drawing; they are the round-1 script's
# pose 1 (right-facing) frames 0/1 and are kept so the round-1 evidence test
# has a named constant.  Native /tmp/sp/g_r1 f00483/f00493: pose 1 frame 0 =
# 0x3B 0x39 0x3F 0x3D 0x43 0x41, frame 1 = 0x47 0x45 0x4B 0x49 0x4F 0x4D
# (the latter is SPECIES5_PATTERNS_B = 0x47.., the round-1 variant of the
# walk-B frame), alternating every ANIM_RELOAD = 0x0A frames.
SPECIES5_PATTERNS_A = (0x3B, 0x39, 0x3F, 0x3D, 0x43, 0x41)
SPECIES5_PATTERNS_B = (0x44, 0x46, 0x48, 0x4A, 0x4C, 0x4E)
# ROM 0x2159/0x215D (walker init l2155h): ANIM_TIMER/ANIM_RELOAD = 0x0A, so
# the 16x24 walk cycle flips frame every 10 frames (measured f00483->f00493).
SPECIES5_ANIM_RELOAD = 0x0A

# ---------------------------------------------------- per-species mini art
# ROM sprite descriptor 0x2016 = `01 01 01 11 0f 10 12 14 0e 13` (1x1, one
# pattern per pose, 7 poses).  This is the per-species MINI sprite: the emerge
# blob (state 0x11, handler 0x1CF2) and the post-shot shrunk body (state 0x0F,
# handler 0x1D94) both jump through 0x1D15, the only place the script is
# written, and both set +0x07 := (ix+0x11) - 1, i.e. pose = species-1.  So
# species N wears SHRINK_PATTERNS[N-1] - seven distinct 8x8 miniatures.
#
# Native evidence (evidence/enemy_mini_sprites.json, tools/capture_enemy_mini.py
# records the SAT pattern, X/Y and an 8x8 framebuffer crop per species):
#   emerge  rounds 16/3/11/4/1/2/9 -> 0x11 0F 10 12 14 0E 13
#   shrunk  the same seven patterns after the ROM's own 0x1D94/0x1D15 init
#           (real post-shot frames also exist for species 5 in
#            /workspace/dice/dyn/shoot2 f01312+, SAT slot base 0xE6)
# The tile is drawn at the object's SAT position + the SMS +1 Y rule, exactly
# like the walker blocks - the ROM rewrites the 1x1 block in place and does NOT
# centre it in the old 16x24 footprint.
SHRINK_PATTERNS = (0x11, 0x0F, 0x10, 0x12, 0x14, 0x0E, 0x13)

# ROM 0x1D0E (emerge init): +0x16 := 0x10 -- the hatch countdown is exactly
# 16 frames for every species/etype (measured on all six round-1 hatches:
# slot 4 f00466->f00482, slot 5 f00506->f00522, ...).
ENEMY_HATCH_DELAY = 16

# ROM 0x1CF2 emerge init (NOT a wobble: the blob is a real ballistic launch
# on the shared flight routine l1EF4H, entered with FLAGS3 bit5 set so the
# terrain probes are skipped):
#   0x1CFC/0x1D05  +0x12/0x13 (VX) = 0x0100 with the DIR bit set, 0xFF00
#                  otherwise -> +-1.0 px/frame, constant for all 16 frames
#   0x1D12         +0x14/0x15 (VY) = 0xFE80 = -0x0180 = -1.5 px/frame
#   l1EF4H 0x1F0A  VY += 0x30 (ENEMY_JUMP_GRAVITY_8_8) every frame BEFORE the
#                  step, and the movement uses the *new* VY (sub_049DH adds
#                  0xC02A, which l1EF4H just overwrote)
#   0x1D33         each active frame decrements +0x16 and JP l1EF4H; the
#                  frame the counter reaches 0 (0x1D39) promotes to the
#                  species and does NOT move
# Measured complete 16-frame sequences (object +8/+9 X and +0xA/+0xB Y):
#   /tmp/sp/g_r1  f00466-f00482 species 5 right: X 0x20->0x2F, Y 0x28.00 ->
#                 0x26.B0 -> 0x25.90 -> 0x34.A0 ... -> 0x28.00 (returns to
#                 the hatch point), /tmp/sp/all_r1 f00506-f00522 species 5
#                 left: X 0x20->0x11, /tmp/sp/g_r11 f00469-f00485 species 7:
#                 X 0xC0->0xCF.
ENEMY_HATCH_VX_8_8 = 0x0100     # +-1.0 px/frame, sign = the spawn DIR bit
ENEMY_HATCH_VY_8_8 = 0xFE80     # signed 16-bit: -0x0180 = -1.5 px/frame

# ------------------------------------------------------- species 1 (0x28BE)
# Terrain-following slider.  The handler at 0x28BE is a six-entry sub-dispatch
# on the FLAGS3 byte (+0x17): the low bit is the direction, bits 1-2 are the
# locomotion mode.  All movement is written straight into the per-frame DX/DY
# channels (0xC028/0xC02A) as 8.8 fixed point -- it never uses the shared
# l1EF4 walk step, which is why the VX field stays at the emerge value
# (+-0x0100) while the observed step is +-1.25 px/frame (DX = +-0x0140).
#
#   0x28D1 table: 0x28DD (FLAGS3 0) 0x2936 (1) 0x29D8 (2)
#                 0x298F (3)        0x2A21 (4) 0x2A89 (5)
#
#   0 = walk left   1 = walk right
#   2 = move down   3 = move up
#   4 = fall left   5 = fall right
SPECIES1_DX_8_8 = 0x0140        # ROM 0x2C1C/0x2C23: DX = +-0x0140 = +-1.25
SPECIES1_DY_8_8 = 0x0140        # ROM 0x2C0E/0x2C15: DY = +-0x0140 = +-1.25
SPECIES1_JUMP_DY_8_8 = 0xFE00   # ROM 0x291D/0x2976/0x2B6D: DY = -0x0200 (up)
SPECIES1_FALL_DY_8_8 = 0x0200   # ROM 0x2A6C/0x2AD4/0x2B89: DY = +0x0200 (down)
SPECIES1_BODY_H = 0x0D          # ROM 0x2BEE init: +0x1C = 0x0D
SPECIES1_BOX_U = 0x02           # ROM 0x2BEE init: +0x1B = 0x02
SPECIES1_SCRIPT = 0xD200        # ROM 0x2BEE init: +0x0C/+0x0D = 0xD200
SPECIES1_HIT_SCRIPT = 0xD21B    # ROM 0x2BB3: +0x0C/+0x0D = 0xD21B
SPECIES1_TIMER16 = 0x41         # ROM 0x2BEE/0x2B50: +0x16 = 0x41
SPECIES1_ANIM_MODE = 4          # ROM 0x2BEE init: +0x02 = 4 (reload script)
SPECIES1_TRANS_TIMER = 0x0A     # ROM 0x2B08: +0x19 = 0x0A (state 0x12 count)
SPECIES1_TRANS_TIMER_B = 0x39   # ROM 0x2B9B: +0x16 = 0x39 (57)
SPECIES1_FLOOR_TIMER = 0x12     # ROM 0x2B9B: +0x19 = 0x12 (18)
SPECIES1_HIT_TIMER = 0x3C       # ROM 0x2BC4: +0x1D = 0x3C (60)
SPECIES1_HIT_LIFE = 0x26        # ROM 0x2BC4: +0x19 = 0x26 (38)
SPECIES1_HIT_ANIM = 0x14        # ROM 0x2BC4: +0x05/+0x06 = 0x14 (20)
SPECIES1_RECOVERY_TIMER = 0x0D  # ROM 0x2CA7: +0x19 = 0x0D (13)
SPECIES1_F21_MAX = 5            # ROM 0x2AF1: f21+1 < 5 keeps the counter
# ROM 0x2B55: 8-byte direction table, index = f18 (0 or 4) + FLAGS3.
SPECIES1_DIR_TABLE = (0x02, 0x03, 0x01, 0x00, 0x03, 0x02, 0x00, 0x01)
# ROM 0x2B5D: 4 x (B1, C1, B2, C2) probe pairs, index = 4 * FLAGS3.
SPECIES1_PROBE_TABLE = (
    (0x04, 0xFF, 0x0C, 0x04),   # 0: (Y+4, X-1),   (Y+0x0C, X+4)
    (0x04, 0x10, 0x0C, 0x10),   # 1: (Y+4, X+0x10),(Y+0x0C, X+0x10)
    (0x10, 0x04, 0x10, 0x0C),   # 2: (Y+0x10, X+4),(Y+0x10, X+0x0C)
    (0xFF, 0x04, 0xFF, 0x0C),   # 3: (Y-1, X+4),   (Y-1, X+0x0C)
)
# ROM 0x2C70: 3 x (box_u, box_d, box_l, box_r), index = (FLAGS3 & 0xFE) // 2.
SPECIES1_BOX_TABLE = (
    (0x02, 0x0F, 0x00, 0x0F),   # FLAGS3 0/1 (walk)
    (0x00, 0x0F, 0x02, 0x0D),   # FLAGS3 2/3 (move down/up)
    (0x00, 0x0F, 0x01, 0x0E),   # FLAGS3 4/5 (fall)
)
# Sprite-script pose -> VRAM pattern numbers are decoded into the bank
# asset (assets/enemy_sprite_banks.json: round scripts at 0xD200 walk /
# 0xD21B transient) by tools/extract_enemy_banks.py and exposed via
# atlas.species1_walk_poses / species1_transient_poses.  They are NOT
# duplicated here; tools/test_enemy_banks.py validates them byte-exactly
# against the native emulator VRAM+RAM dumps.  The artwork behind those
# numbers is the same in every round (one atlas tile set per species); only
# the numeric VRAM placement is per-round.
# ------------------------------------------------------- species 6 (0x2285)
# Continuous arc/bounce mover.  Init 0x233F: +0x1C = 0x10, script 0xD2CC,
# ANIM_MODE = 7 (one-shot reload), VX = +-0x0140 (1.25 px/f, 8.8 big-endian
# at 0x2355/0x2359 or 0x235E/0x2362).
SPECIES6_VX_8_8 = 0x0140          # ROM 0x2355/0x2359: +-0x0140 = +-1.25 px/f
SPECIES6_BODY_H = 0x10            # ROM 0x233F: +0x1C = 0x10 (collision height)
SPECIES6_SCRIPT = 0xD2CC          # ROM 0x2343/0x2347: sprite script pointer
SPECIES6_ANIM_MODE_INIT = 7       # ROM 0x234B: ANIM_MODE = 7 (one-shot reload)
SPECIES6_HOP_VY_8_8 = -0x0300       # ROM 0x22E2: hop vy = 0xFD00 = -3.0 px/f
SPECIES6_HOP_VY_STUCK_8_8 = -0x0500  # ROM 0x22D9: hop vy after 6 frames stuck = -5.0 px/f
SPECIES6_STUCK_FRAMES = 6          # ROM 0x22D1: TIMER_A threshold before big hop
SPECIES6_DELAY_INIT = 1            # ROM 0x2334: first delay band value
SPECIES6_DELAY_STEP = 4            # ROM 0x2338: delay band increment
# Sprite pattern numbers live in the per-round RAM script (0xD2CC), decoded
# by tools/extract_enemy_banks.py and exposed via atlas.species6_poses; the
# numbers differ per round (0x38.. in round 2, 0x98.. in round 24).

# ------------------------------------------------------- species 7 (0x2424)
# Medium walker with group-coordinated re-jumps.  The handler at 0x2424 is a
# distinct state machine: it does NOT run the shared walker body.  Its live
# state lives in FLAGS3 (+0x17), the 0xD000 delay band and TIMER_B (+0x1D).
#
# Init 0x2561: +0x1B = 6, +0x1C = 0x10 (body height), script 0xD315,
# ANIM_MODE = 7, VX = +-0x0130 (1.1875 px/f, big-endian at 0x2590/0x2594 or
# 0x2599/0x259D).  When TIMER_B == 1 on the first frame it also sets bit4 of
# the monster's band byte (0x2569-0x257C), which is the spawner's
# batch-0 stagger latch (sub_079C: TIMER_B = (L-B)*4+1).
SPECIES7_VX_8_8 = 0x0130          # ROM 0x2590/0x2599: +-0x0130 = +-1.1875 px/f
SPECIES7_BODY_H = 0x10            # ROM 0x2565: +0x1C = 0x10 (collision height)
SPECIES7_SCRIPT = 0xD315          # ROM 0x257E/0x2582: sprite script pointer
SPECIES7_ANIM_MODE_INIT = 7       # ROM 0x2586: ANIM_MODE = 7 (one-shot reload)
SPECIES7_F1B_WALK = 0x06          # ROM 0x2561/0x2470: +0x1B = 6 (walk offset)
SPECIES7_F1B_JUMP = 0x00          # ROM 0x24CA/0x251B/0x2536: +0x1B = 0 (jump)
SPECIES7_REJUMP_VY_8_8 = -0x0500  # ROM 0x24D0/0x2513: vy = 0xFB00 = -5.0 px/f
SPECIES7_TIMER_B_REJUMP = 4       # ROM 0x24B3: TIMER_B = 4 before a re-jump
SPECIES7_BAND_HIT = 0x80          # ROM 0x2549: bit7 marks a hit group member
SPECIES7_BAND_READY = 0x40        # ROM 0x24CE/0x2501: bit6 = ready to re-jump
SPECIES7_BAND_COUNTDOWN = 0x20    # ROM 0x2451/0x24FD: bit5 = countdown running
SPECIES7_BAND_STAGGER = 0x10      # ROM 0x257C/0x2551: bit4 = spawner stagger
SPECIES7_BAND_VALUES = (0x21, 0x25, 0x29, 0x2D)  # ROM 0x2553/0x255A hit band
# Sprite pattern numbers live in the per-round RAM script (0xD315), decoded by
# tools/extract_enemy_banks.py and exposed via atlas.species7_poses.  Poses:
# 0 = walk left, 1 = walk right, 2 = jump left, 3 = jump right (ROM 0x2498
# `pose = dir` on landing, 0x24E2/0x252B `pose = dir | 2` on a jump).
# ------------------------------------------------------- species 4 (0x25A2)
# Slow ground walker.  The handler at 0x25A2 is an 8-way jump table on
# FLAGS3 & 7 (0x25CC).  Each branch probes the map at different offsets
# and either sets DX/DY (0x0100 = +-1.0 px/frame) or transitions to
# state 0x15 (launch).  Init 0x2817: +0x1C = 0x0C, +0x05 = 1,
# +0x06 = 9, script 0xD266, +0x02 = 5 (reload), VX = 0.
SPECIES4_BODY_H = 0x0C          # ROM 0x2817: +0x1C = 0x0C (12)
SPECIES4_BODY_H_POSTBULLET = 0x08  # ROM 0x25B5: +0x1C = 0x08 (8)
SPECIES4_SCRIPT = 0xD266        # ROM 0x2827/0x282B: sprite script pointer
SPECIES4_ANIM_TIMER = 1         # ROM 0x281F: +0x05 = 1
SPECIES4_ANIM_RELOAD = 9        # ROM 0x2823: +0x06 = 9
SPECIES4_ANIM_MODE = 5          # ROM 0x282F: +0x02 = 5 (reload script)
SPECIES4_VX_8_8 = 0x0000        # ROM 0x283E/0x2842: VX = 0 (stationary)
SPECIES4_PROBE_COL_A = 5        # ROM 0x28AF: +0x1A = 5
SPECIES4_PROBE_COL_B = 0x0B     # ROM 0x28B3: +0x1E = 11
# State 0x15 (launch) init at 0x288D
SPECIES4_LAUNCH_SCRIPT = 0xD2A9  # ROM 0x2891/0x288D: +0x0C/+0x0D = 0xD2A9
SPECIES4_LAUNCH_ANIM_TIMER = 1   # ROM 0x2895: +0x05 = 1
SPECIES4_LAUNCH_ANIM_RELOAD = 3  # ROM 0x2899: +0x06 = 3
SPECIES4_LAUNCH_FLAGS3 = 0x82    # ROM 0x28A7: +0x17 = 0x82 (airborne + falling)
SPECIES4_LAUNCH_ANIM_MODE = 5    # ROM 0x28AB: +0x02 = 5
# Sprite pattern sets (VRAM numbers) from evidence/enemy_species_traces.json
# species 4 sprite_sets: walk frame 0/1 x facing.
SPECIES4_PATTERNS = {
    (0, 0): (0x3B, 0x39, 0x3F, 0x3D),   # walk A, facing right
    (0, 1): (0x3D, 0x3F, 0x39, 0x3B),   # walk A, facing left
    (1, 0): (0x3B, 0x39, 0x3F, 0x3D),   # walk B, facing right
    (1, 1): (0x3D, 0x3F, 0x39, 0x3B),   # walk B, facing left
}
# ROM 0x27C7: 16 entries x 5 bytes, indexed by FLAGS3 & 0x0F.  Entry layout
# [b0,b1,b2,b3,b4] -> DY = (b1<<8)|b0, DX = (b3<<8)|b2, FLAGS3 = b4.
# Installed by the wall-hit hold (0x27A0) when TIMER_B reaches 0.
SPECIES4_WALL_TABLE = (
    (0xFA00, 0x0700, 0x07),   # 0: DX -6.0, DY +7.0, FLAGS3 0x07
    (0x0400, 0x0700, 0x03),   # 1: DX +4.0, DY +7.0, FLAGS3 0x03
    (0xFB00, 0xFA00, 0x00),   # 2: DX -5.0, DY -6.0, FLAGS3 0x00
    (0xFA00, 0x0300, 0x04),   # 3: DX -6.0, DY +3.0, FLAGS3 0x04
    (0xFA00, 0xFB00, 0x06),   # 4: DX -6.0, DY -5.0, FLAGS3 0x06
    (0x0400, 0xFB00, 0x02),   # 5: DX +4.0, DY -5.0, FLAGS3 0x02
    (0x0700, 0xFA00, 0x01),   # 6: DX +7.0, DY -6.0, FLAGS3 0x01
    (0x0700, 0x0300, 0x05),   # 7: DX +7.0, DY +3.0, FLAGS3 0x05
    (0x0400, 0x0600, 0x02),   # 8: DX +4.0, DY +6.0, FLAGS3 0x02
    (0xFA00, 0x0600, 0x06),   # 9: DX -6.0, DY +6.0, FLAGS3 0x06
    (0xFC00, 0x0300, 0x05),   # 10: DX -4.0, DY +3.0, FLAGS3 0x05
    (0xFC00, 0xFA00, 0x01),   # 11: DX -4.0, DY -6.0, FLAGS3 0x01
    (0x0400, 0xFC00, 0x03),   # 12: DX +4.0, DY -4.0, FLAGS3 0x03
    (0xFA00, 0xFA00, 0x07),   # 13: DX -6.0, DY -6.0, FLAGS3 0x07
    (0x0600, 0x0300, 0x04),   # 14: DX +6.0, DY +3.0, FLAGS3 0x04
    (0x0600, 0xFA00, 0x00),   # 15: DX +6.0, DY -6.0, FLAGS3 0x00
)


# ------------------------------------------------------- species 2 (0x2367)
# Continuous arc/bounce mover.  Init 0x23e8: +0x1C = 0x10, probe cols
# +0x1A = 1 / +0x1E = 14, ceiling probe row +0x21 = 1 (non-zero -> Y+0),
# ANIM_TIMER/RELOAD = 9, script 0xD2D7, ANIM_MODE = 5, VX = +-0x0200
# (2.0 px/f, 8.8 big-endian at 0x2412/0x2416 or 0x241B/0x241F).
SPECIES2_VX_8_8 = 0x0200            # ROM 0x2412/0x241B: +-0x0200 = +-2.0 px/f
SPECIES2_BODY_H = 0x10              # ROM 0x23e8: +0x1C = 0x10 (collision height)
SPECIES2_SCRIPT = 0xD2D7            # ROM 0x2400/0x2404: sprite script pointer
SPECIES2_ANIM_TIMER = 9             # ROM 0x23F8: ANIM_TIMER = 9
SPECIES2_ANIM_RELOAD = 9            # ROM 0x23FC: ANIM_RELOAD = 9
SPECIES2_ANIM_MODE_INIT = 5         # ROM 0x2408: ANIM_MODE = 5 (reload script)
SPECIES2_PROBE_COL_A = 1            # ROM 0x23EC: +0x1A = 1
SPECIES2_PROBE_COL_B = 14           # ROM 0x23F0: +0x1E = 14
SPECIES2_PROBE_CEIL_OFF = 0         # ROM 0x23F4: +0x21 = 1 (non-zero -> Y+0)
SPECIES2_WALL_BOUNCE_TIMER = 10     # ROM 0x23B0: +0x1D = 0x0A
# Hop vy table at ROM 0x23B5, indexed by (R & 6) -> 0, 2, 4, 6:
#   0x23B5: 0x00,0xFE -> 0xFE00 = -2.0 px/f
#   0x23B7: 0x00,0xFD -> 0xFD00 = -3.0 px/f
#   0x23B9: 0x00,0xFC -> 0xFC00 = -4.0 px/f
#   0x23BB: 0x00,0xFB -> 0xFB00 = -5.0 px/f
SPECIES2_HOP_VY_TABLE_8_8 = (-0x0200, -0x0300, -0x0400, -0x0500)

# ------------------------------------------------------------- ENEMYPHYS
# Shrunk-enemy bounce physics (ROM 0x1D69 shot handler, 0x1D94 shrink init,
# 0x1DC6 shrink update, 0x1EF4 physics routine, 0x1DE5/0x1E57 movement and
# wall bounce).  All values are 8.8 fixed point (like the player jump at
# ROM 0x1A05/0x1A32) and were cross-checked against the emulator RAM trace in
# /workspace/dice/dyn/shoot2 (shot at f1311, object k10) and shoot3:
#   f1312 vy=FD80 (knock-up -2.5 px/f), rising; f1330 vy=0080; f1340 vy=0260
#   falling; f1350 vy=FEC8 = exactly -(f1340 vy) after the ground bounce;
#   vx=0200 while airborne, decaying only after landing (f1345+).
SHRUNK_VX_INIT_8_8 = 0x200               # ROM 0x1D69: +-0x200 = +-2.0 px/f
SHRUNK_KNOCKUP_VY_8_8 = 0xFD80           # ROM 0x1D94: initial vy = -0x280
                                         #   = -2.5 px/f (pop-up on the shot)
SHRUNK_GRAVITY_8_8 = 0x30                # ROM 0x1EF4: vy_acc += 0x30 per frame
                                         #   = 0.1875 px/f^2 in 8.8
SHRUNK_TERMINAL_VY_8_8 = 0x0500          # ROM 0x1F17 `cp 005h`: falling vy
                                         #   capped at 0x0500 = 5.0 px/f
SHRUNK_SETTLE_VY_8_8 = 0x0080            # ROM 0x1E29: bounce below 0.5 px/f
                                         #   becomes rest (no micro-jitter)
SHRUNK_FRICTION_NUM = 3                  # ROM 0x1E50: vx *= 3/4 per frame on
SHRUNK_FRICTION_DEN = 4                  #   the ground/settle path
                                         #   (0x0200 -> 0x0180 -> 0x00D8 -> 0)
SHRUNK_REST_VX_THRESH_8_8 = 0x10         # ROM 0x1E26 area: |vx| <= 1/16 px/f
                                         #   => vx = 0 (full rest)
# Geometry of the shrunk blob's collision box, expressed in the object's own
# record frame exactly as SHRINK_INIT writes it (ROM 0x1DAD-0x1DB9):
#     +0x1A (BOX_L) = 1     +0x1B (BOX_U) = 0
#     +0x1C (BOX_D) = 9     +0x1E (BOX_R) = 6
# MAP_PROBE 0x0646 adds the *column* offset to X and the *row* offset to Y, so
# the ROM's box is the rectangle X+1 .. X+6, Y+0 .. Y+9 - i.e. its bottom edge
# is Y+9, NOT Y+17.  The sprite is drawn at the object's SAT position (the ROM
# rewrites the 1x1 descriptor 0x2016 block in place), so the top-left 8x8 tile
# starts at Y+1 on screen (the SMS +1 SAT rule) and its last row is Y+8: the
# box's bottom edge (Y+9) is exactly one past the sprite's last row, which is
# what "standing on the floor" means.
#
# Native floor note (verified from /workspace/dice/dyn/shoot2 object k9/k10,
# map RAM at 0xC800): once the monster's Y >= 207 the deep probe (Y+17) wraps
# via MAP_PROBE's +0x20 row bias into map row 0 (the top border strip), whose
# tiles are solid (0x83).  That wrapped row - not any visible platform row -
# is the "floor" the ROM rests the monster on in the verified scene.  The
# penetration rule (~(Y+10))&7 < vy_hi+1 freezes Y exactly when
# (~(Y+10))&7 < vy_hi+1.  In the verified scene the sprite bottom (Y+8,
# SAT+1 rule) sits slightly above the platform top: no overlap was observed
# there; whether the sprite overlaps the floor depends on the floor layout,
# so this is scene-specific, not a universal rule.  The sprite last row is
# Y+8; the box bottom is Y+9 (one past the last drawn row).
SHRUNK_BODY_X_OFF = 1                    # ROM +0x1A (BOX_L)
SHRUNK_BODY_Y_OFF = 0                    # ROM +0x1B (BOX_U)
SHRUNK_BODY_W = 6                        # +0x1E - +0x1A + 1 = 6 (BOX_R - L + 1)
SHRUNK_BODY_H = 9                        # ROM +0x1C (BOX_D): Y+9 is the feet
# ROM 0x1DB5 (SHRINK_INIT): (ix+0x1C) = 9 - the shrunk body's BODY_H, the value
# sub_066B/sub_06FD add to its SAT Y.  It is the same 9 the box bottom uses,
# so SHRUNK_BODY_H and SHRUNK_BODY_D are deliberately the same number: the
# engine's bounce probes and the player-contact tests must agree on where the
# blob's feet are.
SHRUNK_BODY_D = 9

# Entity type -> behaviour class (ROM 0x0CEE ENTITY_TYPE_TABLE).
# Only types 0-6 are valid: each places a 3x3 BG block (ROM 0x529D+9i) and
# hatches the die's species.  Types 7-15 are NOT direct-sprite enemies - the
# 7-entry table reads past its end into code bytes at 0x0CFC-0x0D0D, no level
# stream or emulator spawn list contains them, and a mid-round poke has no
# effect (ENTITY_SPAWN only runs at round load).  There is no "type 15
# vertical mover": the ROM's only vertical movers are object behaviours.
ENTITY_TYPES_BG_BLOCKS = range(0, 7)
ENTITY_TYPES_INVALID = range(7, 16)     # shipped data never contains these

# --------------------------------------------------------------------- tiles
TILE_SOLID_MIN, TILE_SOLID_MAX = 0x80, 0x83   # ROM 0x2FDB/0x3078/0x3095
TILE_BRICK = 0x83                             # breakable brick tile
BRICK_HITS_TO_BREAK = 3                       # decomp 0x1BB2 (3 hits per tile)
# ROM 0x1BB2: when a breakable tile's counter (map_ptr+0x400) reaches 3 the
# tile byte becomes 0x06 (nametable 0x106 - measured in d_play f00726).
# The extracted bg atlas has no tile 0x106, so a broken tile renders as the
# backdrop colour (atlas logs the fallback once).
TILE_BROKEN_MAP_BYTE = 0x06
TILE_BLANK_MAP_BYTE = 0x00
NAMETABLE_TILE_BASE = 0x100                   # tile = map_byte | 0x100

# ------------------------------------------------------------------- scoring
# SEEDED (points table at ROM 0x355C could not be attributed per event yet;
# the values below are a reasonable arcade-style spread, all in one place).
SCORE_EXTRA_LIFE_CARRY = 4               # decomp: BCD carry >= 4 -> extra life
SCORE_EXTRA_LIFE_AT = 20000              # classic arcade-style thresholds

# -------------------------------------------------------------------- rounds
LIVES_START = 3                          # MEASURED: REMAIN icons = 3 teddies
ROUNDS_PER_LEVEL_CYCLE = 50              # decomp: round > 50 wraps to 1..50
ROUNDS_MAX = 101                         # level_data.json holds rounds 1..101
BONUS_SCREEN_EVERY = 4                   # decomp 0x32B8: every 4th round
CLEARING_FRAMES = 90                     # round-clear pause before the next
                                         # card/bonus (review m9: was 45 due to
                                         # a double timer increment)

# ---------------------------------------------------------------------- flow
TITLE_ATTRACT_DELAY = 600                # frames before the demo starts
CARD_DURATION = ROUND_CARD_FRAMES

# ------------------------------------------------------------- BONUSROUND
# BONUS ROUND ("treasure hunt", ROM state 0x86, /workspace/bonusround/bonus_round.md).
# Entered on a round clear with no live eyeball bugs when the round just
# cleared is N = 2 mod 4 (rounds 2, 6, 10, 14 - ROM 0x331E-0x3324).
BONUS_ROUND_LEVEL = 102                  # BONUSROUND: bonus level in levels.json
BONUS_ROUND_MOD = 4                      # BONUSROUND: (round - 2) % 4 == 0
BONUS_ROUND_OFFSET = 2                   # BONUSROUND: rounds 2, 6, 10, 14
BONUS_VSCROLL = 0x68                     # BONUSROUND: ROM 0xC023 = 0x68 at bonus
                                     # init (player stands on the bottom platform)
BONUS_CHAIN_SLOTS = 12                   # BONUSROUND: ROM 0xCE00..0xCE0B
BONUS_TICK_FRAMES_PER_PX = 0x30          # BONUSROUND: ROM 0xC037 = 0x30 (48-frame
                                     # drain divider, faster than normal play's 128)
# BONUSROUND TIME-bar exhaustion (ROM l3955h - the bonus bar routine that the
# per-frame drain 0x3951 AND the snail eyeball's bite 0x2EB8 both call):
#   ld hl,(0c044h) / dec (hl)          ; the visible bar loses one pixel
#   ld a,(hl) / and 007h / ret nz      ; (X & 7) != 0 -> the cell has pixels
#   ld a,l / cp 082h / jp z,l363ah     ; the pointer reached 0xC682 -> TALLY
# The bar pointer 0xC044 walks the 7 cells of sub_145F backwards (0xC68C ->
# 0xC68A -> ... -> 0xC682 = the SECOND cell, the X byte of the cell at
# X = 0x70 = TIMER_X + 8).  The tally therefore fires after SIX whole cells
# (6 * 8 = 48 px) have been eaten: the FIRST cell (the "T" box) is never
# eaten and 8 px of bar are still visible when the bonus ends.
# Measured /tmp/br13 (natural bonus timeout): the last 0x86 frame has
# C044 = 0xC682 and *(0xC044) = 0x68 = TIMER_X, and the state advances on the
# next frame.  Normal play uses the same pointer test but branches to the
# time-up path 0x14C7 instead of the tally - that rule is NOT changed here.
BONUS_BAR_EXHAUSTED_PX = 8              # = TILE: one cell left on the bar
# BONUSROUND: item ids 1-6 = prizes, 7 = snail (eyeball bug), 8 = live denden
# Score table indices L = 0x11 + 3*(item-1) + count (count 1=single, 3=pair);
# displayed points = 10 x BCD value at ROM 0x355C+3L (see bonus_round.md sec 5)
BONUS_SCORE_TABLE = {                    # BONUSROUND: displayed points (x10)
    16: 1000000,                         # BONUSROUND: PERFECT BONUS (all 6 paired)
    17: 120,                             # BONUSROUND: SPECIAL BONUS (death, 120PTS)
    18: 400, 19: 800, 20: 1000,          # BONUSROUND: item 1 cigarettes
    21: 800, 22: 1600, 23: 2000,         # BONUSROUND: item 2 beer
    24: 1000, 25: 2000, 26: 5000,        # BONUSROUND: item 3 red sneakers
    27: 2000, 28: 4000, 29: 10000,       # BONUSROUND: item 4 blue sneakers
    30: 5000, 31: 10000, 32: 20000,      # BONUSROUND: item 5 toy bear
    33: 10000, 34: 20000, 35: 50000,     # BONUSROUND: item 6 toy monster
}
BONUS_ITEM_NAMES = {                     # BONUSROUND: manual p.8 names
    1: 'CIGARETTES', 2: 'BEER', 3: 'RED SNEAKERS', 4: 'BLUE SNEAKERS',
    5: 'TOY BEAR', 6: 'TOY MONSTER',
}
BONUS_ITEM_ICONS = {                     # BONUSROUND: 2x2 icon tiles (0x3EE9)
    1: (0x74, 0x75, 0x76, 0x77),
    2: (0x64, 0x65, 0x66, 0x67),
    3: (0x68, 0x69, 0x6A, 0x6B),
    4: (0x70, 0x71, 0x72, 0x73),
    5: (0x6C, 0x6D, 0x6E, 0x6F),
    6: (0x60, 0x61, 0x62, 0x63),
}
# BONUSROUND: 20 dice, ROM 0x3CCD: (byte0 = item<<4|pips, map offset LE)
BONUS_STATIC_DICE = [
    (0x22, 132), (0x66, 140), (0x33, 148), (0x55, 156), (0x44, 291),
    (0x55, 299), (0x66, 307), (0x11, 315), (0x66, 450), (0x33, 458),
    (0x44, 466), (0x55, 474), (0x22, 609), (0x33, 617), (0x66, 625),
    (0x44, 633), (0x11, 768), (0x55, 776), (0x22, 784), (0x66, 792),
]
BONUS_DENDEN_SLOTS = (0, 12, 18)         # BONUSROUND: ROM 0x3D6D - one gets item 8
BONUS_SNAIL_SLOTS_A = (2, 9, 13)         # BONUSROUND: ROM 0x3D73 - one gets item 7
BONUS_SNAIL_SLOTS_B = (4, 10, 15)        # BONUSROUND: ROM 0x3D79 - one gets item 7
BONUS_EXTRA_GROUPS = ((3, 21, 11, 17), (1, 6, 8, 14, 19))  # BONUSROUND: 0x3D7F/87
BONUS_TALLY_FRAMES = 240                 # BONUSROUND: frames for the tally screen
BONUS_MESSAGE_FRAMES = 180               # BONUSROUND: frames for the snail msg screen

# ------------------------------------------------------- BONUS SCREENS (0x37D3)
# Pixel coordinates measured from the ROM nametable dumps (col*8, row*8):
#   /tmp/br8/f01200-f01300  normal tally, chain [1,1,2,3,4,5,6,2,2,3,1,6]
#                           -> per-item 800/2000/2000/2000/5000/20000, BONUS 31800
#   /tmp/br10/f01898-f01899 tally with all-zero values (proves right alignment)
#   /tmp/tp/f01321          PERFECT BONUS screen (pair chain, 1,000,000)
#   /tmp/br7/f01351-f01496  SPECIAL BONUS (denden death, 120PTS.)
# Both screens use the 'bonus_tally' CRAM state measured from those frames
# (backdrop 0x35, white ink index 2) and hide the TIME bar / player sprites
# (ROM SAT Y = 0xE0), so the tally draws no sprites at all.
BONUS_TALLY_INK = 2                      # CRAM index of the white font on 0x37D3
BONUS_HUD_LABEL_X = 16                   # "TOP"/"1UP" at nametable column 2
BONUS_HUD_TOP_Y = 8                      # row 1 (value row 3 = y+16)
BONUS_HUD_1UP_Y = 48                     # row 6 (value row 8 = y+16)
BONUS_HUD_SCORE_RIGHT = 80               # scores right-aligned at column 9
BONUS_TALLY_ICON_X = (16, 144)           # columns 2 / 18 (16x16 icons)
BONUS_TALLY_ICON_Y = (88, 112, 136)      # rows 11 / 14 / 17
BONUS_TALLY_SCORE_RIGHT = (112, 240)     # value right edge, columns 14 / 30
BONUS_TALLY_LABEL_X = 72                 # "BONUS" at column 9
BONUS_TALLY_TOTAL_RIGHT = 176            # total right-aligned at column 21
BONUS_PERFECT_LABEL_X = 40               # "PERFECT BONUS" at column 5
BONUS_PERFECT_TOTAL_RIGHT = 208          # total right-aligned at column 25
BONUS_TOTAL_Y = 176                      # row 22
# SPECIAL BONUS screen: snail icon at (16,112) and the three text lines.
# The icon is drawn by the ROM as SPRITE patterns 77 75 / 7B 79: the nametable
# words there are 0x0877/0x0875/0x087B/0x0879, i.e. tile_info bit0 CLEAR (so
# the tile index stays 8-bit: VRAM 0x77*32 = 0xEE0, the sprite pattern table)
# and bit3 SET (sprite palette).  Verified pixel-exact against /tmp/br7/f01496.
# "PTS." is ROM tile 0x25 (the glyph atlas' '%').
BONUS_SPECIAL_ICON = (0x77, 0x75, 0x7B, 0x79)
BONUS_SPECIAL_ICON_X = 16
BONUS_SPECIAL_ICON_Y = 112
BONUS_SPECIAL_TEXT = (
    (64, 96, 'CONGRATULATIONS!'),
    (40, 120, 'SPECIAL BONUS'),
    (184, 120, '120PTS%'),   # ROM tile 0x25 ('%' glyph = the PTS. dot)
    (24, 160, 'BUT DON"T TOUCH THE DENDEN!'),   # ROM 0x34B0: quote, not apostrophe
)
# DENDEN live sprite: SAT slots 27-31 in /tmp/br7/f01048-f01080 are a 2x2
# 16x16 block at X=200/208, Y=91/99 -> sprite patterns 50 51 / 52 53 (VRAM
# 0x0000 + pattern*32, R6 = 0xFB -> sprite base 0).  Verified pixel-exact
# against the live frame /tmp/br7/f01050.ppm.
BONUS_DENDEN_PATTERNS = (0x50, 0x51, 0x52, 0x53)
# SNAIL eyeball bug (item 7): a single 8x8 SPRITE, not a BG tile.  /tmp/br11
# (snail reveal at f980) puts SAT slot 27 at X=107 Y=114 pattern 0x0D, and
# that pattern reproduces /tmp/br11/f01000.ppm (107,115) exactly (54/54
# inked px); f1005 shows the other phase, pattern 0x0C.  The animation
# cadence is not measured, so the first captured frame (0x0D) is drawn.
BONUS_EYEBALL_PATTERN = 0x0D

# --------------------------------------------------------- floor-fire / collapse
# Traced frame-by-frame from the ROM (/tmp/ff_run3, a poke-assisted idle run
# that survives the round-1 enemies).  Three states, all driven by the player
# update selector RAM 0xC070 (sub_2FA7h jumps through the table at 0x2FB3):
#
# 1) entry countdown -- ROM 0x2FB9 (state 1): C072 counts down 255 -> 0, 256
#    frames.  A horizontal camera move of >= 16 px (0x2FC0-0x2FCC: C073 is the
#    last camera byte, A = C073 - cam + 0x10 >= 0x20) resets it to 0.  Nothing
#    else touches it: a standing jump and a shot leave the countdown running
#    (/tmp/ff_fire, /tmp/ff_jump2 jump f501-f547; /tmp/ff_jump, /tmp/ff_fire2
#    shot f500-f506 - C072 keeps decrementing and the fire still starts at
#    f691).  When it reaches 0 the ROM scans DOWN from the feet cell
#    (0x2FD2-0x3010, 28 rows, the feet column and the next one) for the first
#    tile with bit 7 set below 0x84 - 0x80, 0x81, 0x82 OR 0x83 - stores that
#    cell - 1 in RAM 0xC074 and enters state 2.
# 2) idle / FIRE -- ROM 0x302C (PLAYER_ANIM_IDLE): C071 is a 7-frame cycle
#    (0x3031) and every 7 frames C072 decrements (0x3029 initialises it to
#    0x12 = 18).  PLAYER_DRAW (0x303E-0x3064) writes the fire tile 0x0E/0x0F
#    (selected by C072 bit 0) to THREE consecutive nametable cells starting at
#    0xC074.  With the nametable's 0x100 base these are tiles 0x10E / 0x10F -
#    the red/yellow puff art that is already in assets/bg_patterns.json
#    (vram_tile_number 0x10E/0x10F).  Total 1 + 17*7 = 120 frames, 17 draws.
#    Input does NOT cancel this state once entered (the handler never reads
#    the pad).
# 3) collapse -- ROM 0x3065 (PLAYER_ANIM_TICK) + 0x3074 (TILE_COLLISION): for
#    C071 = 1,2,3 the tile at 0xC074 is processed by the ROM's tile-collision
#    routine and 0xC074 advances one cell.  0x83 takes the platform branch
#    (0x307C: zero the cell + sub_30CB with BC=0x0202, a 2x2 decoration
#    pass); 0x80/0x81/0x82 take the wall branch (0x3096-0x30B0: walk up to the
#    real 0x80, sub_30B2 zeroes the 3-cell column, sub_30CB runs with
#    BC=0x0204, a 2x4 pass).  C071 = 4 returns to state 1, so the countdown
#    restarts and the cycle repeats.  The feet lose support and the existing
#    FALL physics takes over.
#
# Frames measured in /tmp/ff_run3: entry starts f436 (C072 255), idle starts
# f691 (C072 18, C074 0xCA0E), first fire tile f692, last f804, expiry f811,
# 3 tiles cleared f812-f814, player falls f814, lands f825 on the row-20 0x80
# wall top.  The second fire starts f1071 at C074 0xCA8E (row 20, all three
# cells 0x80) and its collapse (f1192-f1194) clears that whole wall column.
# The third fire starts f1451 on row 24.
FLOOR_FIRE_ENTRY_FRAMES = 256    # ROM 0x2FB9: C072 255 -> 0 (one frame each)
FLOOR_FIRE_IDLE_FRAMES = 120     # ROM 0x302C: 1 + 17*7 (C072 0x12 -> 0)
FLOOR_FIRE_ANIM_FRAMES = 7       # ROM 0x302C/0x3031: C071 7-frame cycle
FLOOR_FIRE_TILE_A = 0x10E        # ROM PLAYER_DRAW 0x303F-0x3041: C072 even
FLOOR_FIRE_TILE_B = 0x10F        # ROM PLAYER_DRAW 0x303F-0x3041: C072 odd
FLOOR_FIRE_CELLS = 3             # ROM PLAYER_DRAW writes 3 nametable cells
FLOOR_FIRE_MAX_TILE = 0x83       # ROM 0x2FE0/0x2FF6: first tile < 0x84 wins
FLOOR_FIRE_SCAN_X = 124          # ROM 0x2FD2: DE = 0x727C, E = screen X
FLOOR_FIRE_SCAN_Y = 114          # ROM 0x2FD2: D = screen Y (2 px below feet)

# -------------------------------------------------------- P-PAUSE OVERLAY
# The remake-only pause screen (the ROM has no pause).  Its font is inked
# through the atlas recolour API exactly like the bonus tally above:
# atlas.text(surf, s, x, y, pal, color=INK) expects pal to be a 16-entry CRAM
# palette (glyph() maps the font art's ink pixels through pal[color]), so a
# bare RGB tuple can never be passed.  PAUSE_INK is the CRAM index 1 of the
# 'gameplay' state palette: 0x3F = white, the same ink the ROM gives the font
# on the round-intro screen (glyph() docstring), so the labels stay readable
# on the dimmed frame whatever scene is under the overlay.
PAUSE_INK = 1                            # 'gameplay' CRAM 1 = white font ink

# --------------------------------------------------------------- presentation
DEFAULT_SCALE = 4
FPS = 60
