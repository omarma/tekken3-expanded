"""Solo combat of a TTT1 character, converted for the Tekken 3 runtime.

convert() walks the character's move graph in the TTT1 RAM captured at the
selection screen and writes the two packs the runtime reads:
<Name>-TTT1-combat.jmv (records, clips, cancel lists, input sequences) and
<Name>-TTT1-tables.jst (reaction rows, pushback curves, contact groups,
event scripts, opponent-specific rules). Donor motion, input links, hit
damage, attacking bones and active frames are preserved; reactions use the
translated source tables. What has no solo meaning (tag inputs and partner
transitions, the TTT1 round controller, rules of other characters) is left
out and counted; anything else unsupported stops the conversion rather than
being treated as true.
"""
from pathlib import Path
import collections
import hashlib
import struct
from motion import decode
import combat_semantics as solo
import jmv

ROOT = Path(__file__).resolve().parents[2]
BASE_ID = jmv.BASE_ID
NATIVE_EXE_SHA='fbda8b68e5799dbef4af39a161783bc670c15b0aa0e87dce65e210717da19b8c'
# Shared contact tests (2..23), distance, attack class, posture and reaction
# flags. TTT's inserted facing tests shift the later PS1 condition numbers.
CONDITIONS = {i:i for i in range(37)}
CONDITIONS.update({i:i-3 for i in range(40,72) if i!=50})
CONDITIONS.update({70:67,71:68})
CONDITIONS.update({i:i-0x1b for i in range(0x60,0x67)})
CONDITIONS.update({37:76,38:77,39:78})
CONDITIONS.update({i:79+(i-80)%4 for i in range(80,88)})


# TTT1 RAM at the selector: the alias table of the highlighted character (5515 record
# addresses; EMPTY_RECORD in the slots it has no move for) and the move records, 13 words
# each, at their own addresses (RAM mirrored every 4 MiB).
ALIASES, ALIAS_COUNT, EMPTY_RECORD = 0x2a7350, 5515, 0x8009374c


def alias_table(ram):
    return struct.unpack_from(f'<{ALIAS_COUNT}I', ram, ALIASES)


def source_record(ram, address):
    """The 13 words of a TTT1 move record."""
    return struct.unpack_from('<13I', ram, address & 0x3fffff)


# Depth of the PS1 input history read by the sequence matcher 8002CA84.
INPUT_HISTORY = jmv.INPUT_HISTORY
# Contact group with no native counterpart (runtime: never matches a stock clip).
NO_NATIVE_GROUP = 0xffff
# Left out on purpose and counted in the report. The first five are
# structural (other characters' rules, tag inputs and partners, the TTT1 round
# controller). The others keep the conversion going for a semantics not
# identified yet: timed properties with no PS1 counterpart, an opponent-
# specific hit rule kept as the default row, a hit on a bone no mesh carries,
# an input sequence out of range (its cancel entry is dropped).
ALLOWED_EXCLUSIONS = {'other_character_rule', 'native_round_controller',
                      'solo_excluded_tag_input', 'solo_excluded_partner_transition',
                      'solo_excluded_partner_recovery', 'opponent_hit_rule_default',
                      'hit_limb_without_bone', 'input_sequence_out_of_range',
                      'input_sequence_window_clamped'}


STRUCTURAL = {'other_character_rule', 'native_round_controller', 'solo_excluded_tag_input',
              'solo_excluded_partner_transition', 'solo_excluded_partner_recovery'}


def allowed(kind):
    return kind in ALLOWED_EXCLUSIONS or kind.startswith('timed_property_')


def opponent_requirement(code):
    """Codes 0x43..0x63: the rule holds only against a given opponent.

    Same range as the opponent-specific hit rows (dynamic_hits). It also
    appears in cancel lists (six rules for Kazuya, none for Jun): legitimate
    solo conditions, not tag mechanics.
    """
    return code - 0x43 if 0x43 <= code < 0x64 else None


# Laser reactions (Devil / Angel): the record the defender plays when the
# beam hits (alias E23, shared by everyone) carries rules of other
# characters, the Jacks' (movesets 0x10 Gun Jack, 0x13 Jack-2, 0x14 P.Jack):
# at frame 30 they go haywire (E24..E26, the Windmill Punch, with their Clock
# Up / sliding answers). In the arcade the rule tests the fighter that plays
# the record, the defender: kept as this runtime condition (param = moveset,
# src/tekken3_ttt1_combat.c), its moves resolved with that character's
# alias table, read from its own selector capture.
SELF_MOVESET = 83


def moveset_requirement(code):
    """Codes 0x01..0x21: the rule holds for moveset code - 1."""
    return code - 1 if 1 <= code < 0x22 else None


def character_requirement(code, moveset, body):
    """Whether a rule applies to this character (its keys at 0x29EF00), or
    None when it depends on something else."""
    if code in (0,0xed):return True
    if code==0xec:return False
    if 1<=code<0x22:return code-1==moveset
    if 0x22<=code<0x43:return code-0x22!=moveset
    if 0x85<=code<0xa7:return code-0x85==body
    if 0xc9<=code<0xeb:return code-0xc9!=body
    return None


# Codes 0x64..0x84: the rule holds when the tag partner has moveset code - 0x64.
# With no partner in PS1 combat these are dropped, except the ones granted
# here (moveset -> partner taken as always present, and the aliases of what
# that opens). Jin's Omen: Force (b+1+2) then 2,2,3, with Heihachi (13) as
# partner; the stance and its moves (aliases 0x312..0x330) hang off that
# single entry. Their rules on the opponent (more damage and less recoil
# against Kazuya and Jun, deflected by Jin, Heihachi and Devil) go to DYNC
# with OPPONENT_APPLIED: the runtime tests the opponent for those rows only
# (src/tekken3_ttt1_combat.c); the other packs' rows stay as they were.
GRANTED_PARTNERS = {9: (13, range(0x312, 0x331))}
# DYNC row flag (in the opponent word): the runtime applies the condition.
OPPONENT_APPLIED = 0x100


def partner_requirement(code):
    """Codes 0x64..0x84: the partner's moveset, or None."""
    return code - 0x64 if 0x64 <= code < 0x85 else None


def cancel_rows(ram,pointer,stack=()):
    if pointer in stack or len(stack)>8:raise ValueError('Recursive cancel list')
    for k in range(1024):
        row=struct.unpack_from('<7H',ram,(pointer&0x3fffff)+k*14)
        if row[0]==0x800e:return
        if row[0]==0x800d:
            yield from cancel_rows(ram,0x801b3740+row[3]*14,stack+(pointer,))
            continue
        yield row
        if row[0]==0x8000:return
    raise ValueError('Unterminated cancel list')


def hit_data(ram,index,requirement):
    """Resolve the character's normal hit row as the arcade's 801012D4 does.

    Record +0x14 indexes ten-byte hit rows at 800EC8BC. Record +0x28
    contains four limb IDs, not damage. Opponent-specific rows are exported
    separately and resolved against the actual opponent by the adapter.
    """
    dynamic=False
    for i in range(128):
        row=struct.unpack_from('<5H',ram,0xec8bc+(index+i)*10)
        req=requirement(row[0])
        if row[0]==0xffff or req is True:return row,dynamic
        if req is None:dynamic=True
    raise ValueError('Unterminated arcade hit-data list')


def hit_rows(ram,index):
    rows=[]
    for k in range(128):
        row=struct.unpack_from('<5H',ram,0xec8bc+(index+k)*10)
        rows.append(row)
        if row[0]==0xffff:return rows
    raise ValueError('Unterminated arcade hit-data list')


class Conversion:
    """One character's moves on their way to the two packs. convert() runs the phases in
    this order; each leaves what the next ones read as attributes.

    1. __init__: whose moves these are (the keys the rules test, the alias table);
    2. graph: the records to convert and the number of each;
    3. open_tables: the native tables the character's rows are appended to, the counters
       of what is left out;
    4. translate: record by record, its clip, its cancel list, its hit rows, its 14 words,
       its sounds and its timed properties, into the combat pack;
    5. combat_pack, tables_pack: the two files;
    6. refuse_incomplete, report.

    aliases and requirement are the alias table and the keys of the record being
    converted (the host's, a graft donor's, or those of a character a laser reaction
    names): target() and cancels() read them, the phases set them.
    """

    def __init__(self, ram, bank, moveset, body, limb_map, native_exe=None, graft=None):
        if native_exe is None:native_exe=(ROOT/'disc/SLUS_004.02').read_bytes()
        if hashlib.sha256(native_exe).hexdigest()!=NATIVE_EXE_SHA:
            raise ValueError('disc/SLUS_004.02 is not the Tekken 3 USA executable')
        self.native_exe=native_exe[0x800:]
        self.ram,self.bank,self.moveset,self.body,self.limb_map,self.graft=ram,bank,moveset,body,limb_map,graft
        partner,granted_aliases=GRANTED_PARTNERS.get(moveset,(None,())) if graft is None else (None,())
        self.host_requirement=lambda code:True if partner is not None and partner_requirement(code)==partner \
            else character_requirement(code,moveset,body)
        solo.TRUNCATED_EVENTS.clear()
        solo.SKIPPED_EVENTS.clear()
        solo.SFX_INDEXES.clear()
        self.host_aliases=alias_table(ram)
        self.granted_records={self.host_aliases[a] for a in granted_aliases}
        # The record being converted decides the alias table and keys in use.
        self.aliases,self.requirement=self.host_aliases,self.host_requirement
        self.graft_aliases=self.graft_requirement=None

    # ------------------------------------------------------------ 2. the graph

    def walk(self, pending, addresses, aliases, requirement, stop=frozenset()):
        """Follow the character's actual graph, including moves shared with others. A diff of
        their alias tables alone omits shared recovery and attack destinations."""
        ram=self.ram
        while pending:
          v=source_record(ram,pending.pop())
          targets=[v[4]&65535]
          for cmd,req,param,nxt,kind,window,end in cancel_rows(ram,v[3]):
              # A rule conditioned on the opponent is still the character's:
              # its destination must join the graph, or cancels() keeps it
              # without being able to resolve it.
              owned=requirement(req&255) is True or opponent_requirement(req&255) is not None
              if cmd==0x8000 or (owned and not (cmd<0x8000 and cmd&0x4000) and
                  (req>>8)&127 in CONDITIONS and solo.transition(kind) is not None and not kind&0x3f80):
                  targets.append(nxt)
          for hit in hit_rows(ram,v[5]&65535):
              for reaction_id in (hit[2],hit[3]):
                  if reaction_id:targets.extend(solo.reaction(ram,reaction_id)[7:])
          for target_alias in targets:
              if 0<=target_alias<len(aliases):
                  address=aliases[target_alias]
                  if address not in addresses and address not in stop:
                      addresses.add(address);pending.append(address)

    def graph(self, records, aliases_of):
        """The records to convert, in their final order: addresses, indices (address ->
        number) and raw (the 13 words of each in TTT1 RAM); and whose each one is:
        grafted, laser_victims, self_aliases, self_context."""
        ram,graft,moveset=self.ram,self.graft,self.moveset
        aliases=host_aliases=self.host_aliases
        host_requirement=self.host_requirement
        addresses = {x['address'] for x in records}
        # Common locomotion supplies crouching, walking and turning for the donor.
        addresses.update(a for a in aliases[56:344] if a != EMPTY_RECORD)
        native_aliases=solo.native_aliases()
        native_aliases={k:v for k,v in native_aliases.items() if aliases[v]!=EMPTY_RECORD}
        addresses.update(aliases[v] for v in native_aliases.values())
        self.walk(list(addresses), addresses, host_aliases, host_requirement)
        grafted=set()
        self_context={}
        if graft:
            # A donor alias whose slot the host fills with its own move (stance,
            # crouch, walks, recoveries) resolves to the host's: grafted moves
            # come back to the host's stance, not into the donor's whole graph.
            graft_aliases=tuple(h if h in addresses and h!=EMPTY_RECORD and d not in graft['roots'] else d
                                for h,d in zip(host_aliases,graft['aliases']))
            graft_requirement=lambda code:character_requirement(code,graft['moveset'],graft['body'])
            roots={a for a in graft['roots'] if a not in addresses}
            grafted|=roots
            # A record the host already has is the host's: the walk stops there.
            self.walk(list(roots), grafted, graft_aliases, graft_requirement, frozenset(addresses))
            addresses|=grafted
            self.graft_aliases,self.graft_requirement=graft_aliases,graft_requirement
        # The reactions of the host's lasers (limb 24), and the moves of the
        # characters their rules name (SELF_MOVESET), walked as a graft is.
        laser_victims=set()
        for a in list(addresses):
            v=source_record(ram,a)
            if solo.TTT1_LASER in struct.pack('<I',v[10]):
                for hit in hit_rows(ram,v[5]&65535):
                    for reaction_id in (hit[2],hit[3]):
                        if reaction_id:laser_victims.update(host_aliases[t] for t in solo.reaction(ram,reaction_id)[7:]
                                                            if 0<=t<len(host_aliases))
        laser_victims&=addresses
        self_aliases={}
        for a in sorted(laser_victims):
            for cmd,req,param,nxt,kind,window,end in cancel_rows(ram,source_record(ram,a)[3]):
                m=moveset_requirement(req&255)
                if cmd==0x8000 or m is None or m==moveset or not aliases_of:continue
                if m not in self_aliases:
                    other=aliases_of(m)
                    if other is None:continue
                    # As for a graft: an alias the host fills (stance, its own
                    # reactions when the Windmill Punch hits it) stays the host's;
                    # only those it leaves on the empty record take the other's.
                    self_aliases[m]=tuple(h if h in addresses and h!=EMPTY_RECORD else d for h,d in zip(host_aliases,other))
                other=self_aliases[m]
                if not 0<=nxt<len(other) or other[nxt]==EMPTY_RECORD:continue
                self_set=set()
                other_requirement=lambda code,m=m:character_requirement(code,m,None)
                if other[nxt] not in addresses:
                    self_set.add(other[nxt])
                    self.walk([other[nxt]],self_set,other,other_requirement,frozenset(addresses))
                for r in self_set:self_context.setdefault(r,(other,other_requirement))
        addresses|=set(self_context)
        # TTT1 aliases with no Tekken 3 entry, played on a juggled victim by the
        # arcade (solo.JUGGLE_ALIASES). Appended after the others: the number of
        # every other record stays what it was (combos, move lists, batteries).
        extra={aliases[a] for a in solo.JUGGLE_ALIASES if aliases[a]!=EMPTY_RECORD}-addresses
        base=set(addresses)
        self.walk(list(extra),extra,host_aliases,host_requirement,frozenset(base))
        self.native_aliases,self.grafted,self.laser_victims=native_aliases,grafted,laser_victims
        self.self_aliases,self.self_context=self_aliases,self_context
        self.addresses = sorted(base)+sorted(extra-base)
        self.indices = {a:i for i,a in enumerate(self.addresses)}
        self.raw = [source_record(ram, a) for a in self.addresses]

    def context(self, address):
        """(alias table, keys) of a record: a laser reaction's character, the graft donor's or the host's."""
        if address in self.self_context:return self.self_context[address]
        return (self.graft_aliases,self.graft_requirement) if address in self.grafted else (self.host_aliases,self.host_requirement)

    # ------------------------------------------------------------ 3. the tables, the counters

    def open_tables(self):
        ram,raw,native_exe=self.ram,self.raw,self.native_exe
        self.skipped = collections.Counter()
        # Where each omission lies (record address), for kinds that are not structural.
        self.omitted_at = collections.defaultdict(list)
        self.current = 0            # address of the record being converted
        self.index = 0              # and its number
        self.self_rules = 0
        self.omitted_conditions = collections.Counter()
        self.opponent_rules = []
        self.patterns = {}
        self.groups=solo.motion_groups(ram)
        self.event_scripts={}
        self.rx_ids=sorted({idx for v in raw for row in hit_rows(ram,v[5]&65535) for idx in row[2:4]})
        self.dynamic_hits=[]
        self.distance_hits=[]
        # The native reaction table contains 633 records. Preserve stock fighters;
        # append the character's source-derived rows and original pushback curves.
        self.rx_map={idx:633+i for i,idx in enumerate(self.rx_ids)}
        self.rx_blob=bytearray(native_exe[0xce8:0xce8+633*42])
        self.push_blob=bytearray(native_exe[0x75c:0xce8])
        self.push_offsets={}
        self.counter_blob=bytearray(native_exe[0x77dc:0x7c10])

    def lose(self, kind, detail=None):
        self.skipped[kind] += 1
        if kind not in STRUCTURAL:self.omitted_at[kind].append((self.current, detail))

    # ------------------------------------------------------------ 4. the records

    def input_pattern(self, cmd):
        """The pack's command for a TTT1 input sequence, or None when it cannot be kept."""
        patterns=self.patterns
        if cmd not in patterns:
            start=0x772+cmd*2
            words=[]
            for k in range(65):
                value=struct.unpack_from('<H',self.ram,start+k*2)[0]
                words.append(value)
                if k and not value:break
            else:raise ValueError('Unterminated input sequence')
            if not words[0] or len(words)<3:
                return None      # the cancel entry is dropped (counted)
            if words[0]>INPUT_HISTORY:
                # T3 keeps 60 input entries (circular, 8002CA84); TTT1 allows
                # longer windows (Armor King's chain throws: 94 and 114). The
                # sequence stays playable within the last 60, and counted.
                words[0]=INPUT_HISTORY;self.lose('input_sequence_window_clamped',f'{cmd:04x}')
            patterns[cmd]=(jmv.SEQUENCE+len(patterns),words)
        return patterns[cmd][0]

    def target(self, alias):
        """The move number of a TTT1 alias in the current alias table, or None."""
        aliases,indices=self.aliases,self.indices
        if alias == 56: return jmv.STANCE
        if 0 <= alias < len(aliases) and aliases[alias] in indices:
            return BASE_ID + indices[aliases[alias]]
        return None

    def required_target(self, alias):
        resolved=self.target(alias)
        if resolved is None:
            raise ValueError(f'Unconverted solo animation destination {alias:04x}')
        return resolved

    def cancels(self, pointer):
        """The pack's entries for a TTT1 cancel list, for the record being converted."""
        ram,skipped,indices=self.ram,self.skipped,self.indices
        emitted = 0
        for cmd,req,param,nxt,kind,window,end in cancel_rows(ram,pointer):
            dest = self.target(nxt)
            if cmd == 0x8000:
                # End-of-animation links also carry a transition and facing
                # flags. Forcing type 6 loses the half-turn on back-facing
                # recovery (for example alias C1 -> C2 uses source 800B).
                transition = solo.transition(kind)
                if transition is None or kind & 0x1f80:
                    raise ValueError(f'Unconverted recovery transition {kind:04x}')
                # Source bit 13 requests a partner swap at 800FF424. Solo
                # recovery keeps the actor and the base facing transition.
                if kind & 0x2000:skipped['solo_excluded_partner_recovery']+=1
                yield jmv.cancel(jmv.END,0,0,self.required_target(nxt),transition,window,end)
                emitted += 1
                return
            owner=self.requirement(req&255)
            opponent=opponent_requirement(req&255)
            if owner is None and opponent is not None:
                # The rule is the character's own; it is the opponent it
                # depends on. Kept, with the condition exported apart (DYNC).
                owner=True
            m=moveset_requirement(req&255)
            if owner is False and self.current in self.laser_victims and m in self.self_aliases:
                # Another character's rule on a laser reaction: the defender's.
                other=self.self_aliases[m]
                dest=BASE_ID+indices[other[nxt]] if 0<=nxt<len(other) and other[nxt] in indices else None
                transition=solo.transition(kind)
                if (req>>8)&127 or cmd>=0x8000 or cmd&0x4000 or dest is None or transition is None or kind&0x3f80:
                    raise ValueError(f'Unconverted laser reaction rule {req:04x} -> {nxt:04x}')
                self.self_rules+=1
                yield jmv.cancel(cmd,SELF_MOVESET,m,dest,transition,window,end)
                emitted += 1
                continue
            if owner is False:
                skipped['other_character_rule']+=1;continue
            if cmd<0x8000 and cmd&0x4000:
                skipped['solo_excluded_tag_input']+=1;continue
            if (0x64<=req&255<0x85 and owner is not True) or 0xa7<=req&255<0xc9 or kind&0x3f80 or (req>>8)&127 in (88,89,90,91,92):
                skipped['solo_excluded_partner_transition']+=1;continue
            if (req>>8)&127==95:
                # TTT's round-defeat signal; the PS1 round controller enters
                # native D6C/D6D, mapped to the character's defeat motions.
                skipped['native_round_controller']+=1;continue
            # Bit 7 gates the opponent's tag state (800FE1B8..800FE238).
            # With no tag partner in PS1 combat that gate permits the normal
            # low-seven-bit condition; it is not a new condition number.
            # Matching condition handlers were compared in the two executables.
            condition=CONDITIONS.get((req>>8)&127)
            if owner is None or condition is None:
                self.omitted_conditions[f'{req:04x}']+=1
                skipped['conditional_requirement'] += 1; continue
            if dest is None:
                skipped['unmapped_destination'] += 1; continue
            transition = solo.transition(kind)
            if transition is None or kind & 0x3f80:
                skipped['transition_type'] += 1; continue
            if cmd in (0x8001,0x8002):cmd+=0x4000
            elif cmd>=0x800f:
                cmd=self.input_pattern(cmd)
                if cmd is None:self.lose('input_sequence_out_of_range',f'{nxt:04x}');continue
            elif cmd>=0x8000 or cmd&0x4000:
                skipped['special_input']+=1;continue
            if condition==74:
                param|=0x8000  # Source alias checked by the contact bridge.
            elif condition==75:
                if param not in self.groups:
                    # TTT-only group (Jack-2 / P. Jack: 52nd list). No native
                    # group matches it; only a guest clip can satisfy it.
                    clips=solo.group_at(ram,param)
                    if clips is None:raise ValueError(f'Unknown contact group {param:x}')
                    self.groups[param]=(NO_NATIVE_GROUP,clips)
                param|=0x4000
            # Bit 15/14 became bit 7/6 in the PS1 transition byte.
            if opponent is not None:
                self.opponent_rules.append((self.index,emitted,opponent|(OPPONENT_APPLIED if self.current in self.granted_records else 0)))
            yield jmv.cancel(cmd,condition,param,dest,transition,window,end)
            emitted += 1

    def graft_links(self, i, converted):
        """The graft's links of record i put ahead of its own entries (converted, changed in place)."""
        ram,graft,addresses,indices,skipped,opponent_rules=self.ram,self.graft,self.addresses,self.indices,self.skipped,self.opponent_rules
        for host,donor,*own in (graft or {}).get('links',()):
            if host!=addresses[i]:continue
            # The donor record's entries into the grafted moves, with the
            # donor's aliases and keys, ahead of the host's recovery; and its
            # links back to its own slot (the early-press buffer of the
            # follow-up), which the host fills with its own move.
            self.aliases,self.requirement=self.graft_aliases,self.graft_requirement
            before=len(opponent_rules)
            # Only the entries into the grafted moves are kept: what the
            # donor's others would count (moves not grafted) is not a loss.
            counted=skipped.copy()
            keep={indices[a] for a in self.grafted}|({i} if own and own[0] else set())
            extra=[e for e in self.cancels(source_record(ram,donor)[3])
                   if struct.unpack_from('<H',e)[0]!=jmv.END and
                   struct.unpack_from('<H',e,6)[0]-BASE_ID in keep]
            skipped.clear();skipped.update(counted)
            self.aliases,self.requirement=self.context(addresses[i])
            if not extra:raise ValueError(f'Graft link {donor:08x} -> {host:08x} leads to no grafted move')
            converted[0:0]=extra
            # Opponent-specific rules name their entry by position: the
            # host's move down by the entries put ahead. The donor's would
            # be numbered among entries filtered out: refused.
            host_rows=[r for r in opponent_rules[:before] if r[0]==i]
            opponent_rules[:before]=[r for r in opponent_rules[:before] if r[0]!=i]+[(r[0],r[1]+len(extra),r[2]) for r in host_rows]
            if len(opponent_rules)>before:
                raise ValueError(f'Graft link {donor:08x}: opponent-specific rules not supported')

    def hit(self, i, v):
        """The hit row of record i that holds for this character; its rows that depend on
        the opponent or on the distance go to their tables."""
        ram,rx_map=self.ram,self.rx_map
        hit,dynamic_hit=hit_data(ram,v[5]&65535,self.requirement)
        if hit[4]:self.distance_hits.append((i,hit[4],rx_map[hit[3]],rx_map[hit[2]]))
        if dynamic_hit:
            variants=hit_rows(ram,v[5]&65535)
            if any(not 0x43<=row[0]<0x64 or row[1:]!=variants[0][1:] for row in variants[:-1]) or any(
                variants[0][k]!=hit[k] for k in (3,4)):
                # Untranslated: keep the default hit row against everyone.
                self.lose('opponent_hit_rule_default')
            else:
                mask=sum(1<<(row[0]-0x43) for row in variants[:-1])
                # High halfwords: damage + 1 against those opponents / the
                # others, when it differs (Roger, Baek, Bruce: 19 vs 20).
                alt,normal=rx_map[variants[0][2]],rx_map[hit[2]]
                if variants[0][1]!=hit[1]:
                    alt|=(variants[0][1]+1)<<16;normal|=(hit[1]+1)<<16
                self.dynamic_hits.append((i,mask,alt,normal))
        return hit

    def record(self, i, v):
        """Record i (v: its 13 words in TTT1 RAM) and its data blocks, into the combat pack."""
        ram,bank,addresses,rx_map,append=self.ram,self.bank,self.addresses,self.rx_map,self.pack.append
        source=v[0];self.current=addresses[i];self.index=i
        self.aliases,self.requirement=self.context(addresses[i])
        if source not in self.clips:
            self.clips[source]=append(jmv.clip([decode(bank,source,f) for f in range(bank[source])]))
        converted=list(self.cancels(v[3]))
        self.graft_links(i,converted)
        # A nested group can end without the parent sentinel.
        if not converted or struct.unpack_from('<H',converted[-1])[0]!=jmv.END:
            converted.append(jmv.cancel(jmv.END,0,0,self.required_target(v[4]&65535),6,0,0))
        # Flattened subroutines return at 800e; only the outer list terminates.
        cp=append(b''.join(converted))
        hit=self.hit(i,v)
        damage=hit[1]
        t=[0]*jmv.WORDS
        # Attributes: TTT1's window kinds renumbered to T3's (the low crush, B179).
        t[jmv.CLIP]=self.clips[source];t[jmv.ATTRIBUTES]=solo.attributes(v[1]);t[jmv.LEVEL]=v[2];t[jmv.CANCELS]=cp
        # Both engines add the high halfword to facing at recovery.
        t[jmv.RECOVERY]=(v[4]&0xffff0000)|self.required_target(v[4]&65535)
        # Only the low halfword becomes damage. The signed high halfword is the
        # horizontal speed of the airborne window (T3 8003F3E8): dropping it
        # turns forward and back jumps into vertical ones.
        t[jmv.DAMAGE]=(v[5]&0xffff0000)|damage
        t[jmv.FRAMES]=(v[6]&0xffffff00)|bank[source]
        sounds,animation_events=solo.sound_events(ram,v[7])
        for event in animation_events:
            if event:self.event_scripts[1024+event]=solo.event_script(ram,event)
        t[jmv.SOUNDS]=append(jmv.sounds(sounds))
        props,omitted_props=solo.properties(ram,v[8])
        t[jmv.PROPERTIES]=append(jmv.properties(props))
        for frame,kind,arg in omitted_props:self.lose(f'timed_property_{kind:02x}',f'frame {frame} arg {arg}')
        t[jmv.FLAGS]=solo.flags(v[9])
        # A limb no mesh carries (Kunimitsu 22) is counted.
        t[jmv.LIMBS]=solo.hit_limbs(v[10],source,self.body,self.limb_map,lambda limb:self.lose('hit_limb_without_bone',limb))
        t[jmv.ACTIVE]=((v[11]&0xffff)<<8)|((v[11]>>16)&255)
        t[jmv.REACTION]=(v[12]&65535)|(rx_map[hit[2]]<<16)
        t[jmv.DISTANCE]=len(self.counter_blob)//4
        # TTT 800FB378..800FB3D0 uses hit[3] only inside hit[4] distance.
        # The native distance table has the same (reaction, threshold) pair.
        # Both its selector and its range-test base must be relocated.
        self.counter_blob.extend(struct.pack('<HH',rx_map[hit[3]] if hit[4] else rx_map[hit[2]],hit[4]))
        self.pack.record(i,t,source,addresses[i],len(converted))

    def translate(self):
        # The combat pack (tools/ttt1/jmv.py): its data blocks as the records come.
        self.pack=jmv.Writer(len(self.raw))
        self.clips={}               # clip in the TTT1 bank -> its block in the pack
        for i,v in enumerate(self.raw):self.record(i,v)

    # ------------------------------------------------------------ 5. the two files

    def combat_pack(self):
        self.aliases,self.requirement=self.host_aliases,self.host_requirement
        return self.pack.finish(self.indices[self.aliases[56]],list(self.patterns.values()))

    def tables_pack(self):
        ram,indices,rx_blob,push_blob,push_offsets,counter_blob=self.ram,self.indices,self.rx_blob,self.push_blob,self.push_offsets,self.counter_blob
        host_rx={idx for a,v in zip(self.addresses,self.raw) if a not in self.grafted for row in hit_rows(ram,v[5]&65535) for idx in row[2:4]}
        for idx in self.rx_ids:
            self.aliases=self.host_aliases if idx in host_rx else self.graft_aliases
            r=solo.reaction(ram,idx)
            fields=[]
            for k,value in enumerate(r[:7]):
                if k in (1,3,5,6) and value:
                    if value not in push_offsets:
                        push_offsets[value]=len(push_blob)//2
                        push_blob.extend(ram[value&0x3fffff:(value&0x3fffff)+20])
                    value=push_offsets[value]
                fields.append(value&65535)
            rx_blob.extend(struct.pack('<21H',*(self.required_target(a) for a in r[7:]),*fields))
        tables=bytearray(32)+rx_blob+push_blob+counter_blob
        def chunk(name,payload):
            tables.extend(name+struct.pack('<I',len(payload))+payload)
        self.aliases=self.host_aliases
        chunk(b'ALIA',b''.join(struct.pack('<HH',native,self.target(source)) for native,source in sorted(self.native_aliases.items())))
        chunk(b'SRCA',struct.pack(f'<{ALIAS_COUNT}I',*self.aliases))
        chunk(b'GRUP',b''.join(struct.pack('<HHI',source,native,len(clips))+struct.pack(f'<{len(clips)}I',*clips)
                             for source,(native,clips) in sorted(self.groups.items())))
        chunk(b'EVNT',b''.join(struct.pack('<II',i,len(events))+struct.pack(f'<{len(events)}I',*events)
                             for i,events in sorted(self.event_scripts.items())))
        chunk(b'DYNH',b''.join(struct.pack('<4I',*row) for row in self.dynamic_hits))
        # Only when there are some, so packs without such rules keep their layout.
        if self.opponent_rules:
            chunk(b'DYNC',b''.join(struct.pack('<HHI',*row) for row in self.opponent_rules))
        # The laser reaction moves of the characters SELF_MOVESET names: played
        # by the defender from this pack, their rules are the defender's.
        if self.self_context:
            chunk(b'DEFR',b''.join(struct.pack('<H',indices[a]) for a in sorted(self.self_context)))
        struct.pack_into('<8I',tables,0,0x3154534a,2,len(tables),len(rx_blob)//42,len(push_blob),len(counter_blob)//4,0,0)
        return bytes(tables)

    # ------------------------------------------------------------ 6. the verdict

    def refuse_incomplete(self):
        unresolved={kind:n for kind,n in self.skipped.items() if not allowed(kind)}
        if unresolved or self.omitted_conditions:
            raise ValueError(f'Incomplete solo conversion: {unresolved}, conditions {dict(self.omitted_conditions)}')

    def report(self, combat):
        return dict(records=len(self.raw),clips=len(self.clips),cancel_entries=sum(e.cancels for e in jmv.entries(combat)),
                    input_sequences=len(self.patterns),omitted_rules=dict(self.skipped),omitted_conditions=dict(self.omitted_conditions.most_common()),
                    omitted_at={k:[(f'{a:08x}',d) for a,d in v] for k,v in self.omitted_at.items()},sha256=hashlib.sha256(combat).hexdigest(),
                    status='Solo source graph converted',
                    grafted_records=len(self.grafted),
                    animation_event_scripts=len(self.event_scripts),opponent_specific_hit_records=len(self.dynamic_hits),
                    opponent_specific_cancel_rules=len(self.opponent_rules),
                    defender_specific_cancel_rules=self.self_rules,laser_reaction_moves=len(self.self_context),
                    distance_specific_hit_records=len(self.distance_hits),
                    native_entry_points=len(self.native_aliases),native_fallback_templates=[],
                    source_default_reaction=f'{EMPTY_RECORD:08x}' if EMPTY_RECORD in self.indices else None,
                    truncated_event_scripts=dict(solo.TRUNCATED_EVENTS),
                    skipped_event_entries={i:sorted(k) for i,k in sorted(solo.SKIPPED_EVENTS.items())},
                    sound_indexes=sorted(solo.SFX_INDEXES | set(solo.ENGINE_SOUNDS)),
                    limits=['Native fight camera replaces TTT1 camera scripts',
                            'Accessories keep a rigid attachment, without secondary physics'])


def convert(ram, bank, records, moveset, body, limb_map, native_exe=None, graft=None, aliases_of=None):
    """Returns (combat pack, tables pack, report).

    ram: 4 MiB TTT1 RAM with the character highlighted at the selector;
    bank: the verified TTT1 banked ROMs; records: the character's own move
    records (motion.export); moveset, body: its keys at 0x29EF00; limb_map:
    TTT1 accessory bone -> PS1 bone, from the converted model.

    graft: moves of another character added to this one (Devil Jin: Jin with
    Devil's moves). Every character's move records stay resident in TTT1 RAM;
    only the alias table (and the keys the rules test) differ. A dict with
    aliases (the donor's 5515 alias words, from its own selector capture),
    moveset and body (its keys), roots (donor record addresses to add) and
    links ((host record, donor record) pairs: the donor record's cancel
    entries that lead into the grafted records are added to the host
    record, ahead of its own so that the donor's version of an input wins;
    a third item True also copies the donor's links back to its own slot).
    Grafted records are converted with the donor's aliases and keys; a
    record the host already has stays the host's.

    aliases_of: moveset key -> that character's 5515 alias words (or None),
    for the rules of other characters kept on the laser reactions
    (SELF_MOVESET)."""
    c=Conversion(ram,bank,moveset,body,limb_map,native_exe,graft)
    c.graph(records,aliases_of)
    c.open_tables()
    c.translate()
    combat=c.combat_pack()
    tables=c.tables_pack()
    c.refuse_incomplete()
    return combat,tables,c.report(combat)
