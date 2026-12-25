# Body and pose check: real bodies in real positions (Jermont's rule, 2026-12-24 22:50 CT)

A drawn figure must look like a real body in that position. Every panel that shows a person, or a part of one, gets a pose record and an eye review. The record says how the body should sit in the frame; the review says whether the drawing matches it.

## 1. What every panel declares (machine checked)

One record per panel in `poses/issue-NN.json`:

```json
{"panel": "p01", "figures": [
  {"who": "Vacua", "posture": "crouch", "support": "both feet and right knee",
   "joints": {"spine_flex": 35, "neck_turn": 0, "shoulder_flex_r": 60, "elbow_flex_r": 80},
   "hands": {"right": "grip on string, thumb up", "left": "grip on string"},
   "contact": ["right knee on concrete", "string runs to left hand"],
   "gaze": "down the string line"},
  {"who": "worker 1", "posture": "stand", "support": "both feet", ...}
 ], "action": "crouch", "carry_in": "Healthy, pain 0, fatigue 2",
 "result": "pass", "note": "what the eye review saw", "reviewer": "Buffy", "date": "2026-12-24"}
```

Postures, from the list only: stand, crouch, kneel, sit, lie, walk, run, climb, lean, reach, carry, turn, tip-toe.

## 2. Limits a real body keeps

These numbers are adult ranges in degrees. The script refuses a record outside them and says why.

- Neck turn (rotation left or right): 0 to 80. Neck tilt side to side: 0 to 40. Neck bend forward: 0 to 50. A head turned 90 or more in a close shot is broken.
- Spine bend forward: 0 to 60 (standing), to 90 in a crouch or kneel. Spine side bend: 0 to 25. Spine twist: 0 to 40.
- Shoulder raise forward or sideways: 0 to 180. Shoulder pulled back: 0 to 50.
- Elbow bend: 0 to 145. Straight arm is 0 to 5, never locked past 0 backwards.
- Forearm twist (palm up to down): 0 to 180.
- Wrist bend up or down: 0 to 70. Wrist side to side: 0 to 30.
- Hip bend: 0 to 120 (knee to chest). Hip spread: 0 to 45.
- Knee bend: 0 to 135. A kneel on one knee is 90 on the front leg. Legs never bend sideways.
- Ankle: 0 to 45.
- A two-handed tool: both hands on the shaft, both arms within reach of each other. A rake, a string line, a linen stack, the frame on the arm.

## 3. Balance, weight and contact

1. A figure standing still has its weight above its feet. In a walk, one foot is on the ground. In a run, one foot is airborne and the body leans forward.
2. A crouch or a kneel puts weight on feet and on the ground with a knee or a hand. A body does not float between poses.
3. A hand that grips an object wraps it: fingers on one side, thumb on the other. A palm that pushes is flat and the wrist bends back a little. A hand lifted to the mouth, the face or the ear is within forearm reach of it.
4. A hand on another person's shoulder or arm shows weight: thumb over, fingers behind, arm straight or nearly so.
5. Carrying: a stack of linens, a cub in the jacket, a mug, a notebook. Both arms or one arm supports it from below or from the side. A carried thing does not hang from a hand that is open.
6. A seated figure: thighs on the seat, knees at about 90, feet on the floor or crossed, head above the hips. A seated figure's eye line is lower than a standing one.
7. A person lifting, pushing or pulling leans into it. A body pushing with both arms has one foot back.
8. Shadows and reflections follow the light named in the scene brief; the figure is not lit from two sides.

## 4. Hands and feet by view

- Close and insert views: four fingers and a thumb, each attached to a palm. Thumb on the inner side (thumb toward the body on a hand hanging palm forward). No sixth finger, no thumb on the outside.
- The hand on the rim of a cup or a paper cup: fingers on the far side, thumb on the near side, wrist slightly bent.
- From behind: the back of the head hides the face. A turned head shows one ear and a wedge of cheek at most.
- Foreshortening: a hand reaching toward the camera is larger than the head beside it. A forearm pointing at the camera hides part of the upper arm.
- Feet: toes point where the feet go, not back toward the heel. A boot on gravel sits on the gravel and its weight flattens the shadow under it.
- Animals: a cub on four paws, all four on the ground when it stands, head low when it steps out. A cub's tail is behind it.

## 5. Story state against the action

The Health and Condition state in the scene brief is checked against the action, as the scene engine already does. The pose check repeats it: pain 7+ or fatigue 8+ refuses a run, a fast turn or a sudden lift without a named story reason.

## 6. What the eye review looks at, in this order

1. Does the drawing show the pose the record declares? A knee that the record says is on the ground is on the ground.
2. Joints within the limits above. An arm that comes out of the ribcage, a leg that bends the wrong way, a wrist folded back on itself, a head turned past the shoulder.
3. Weight and contact. Floating feet, hands that do not touch the thing they hold, a chair that does not carry the sitter.
4. Hands and feet. Count them, check the thumb side, check the grip.
5. Scale between people. A seated person's head stays below a standing one beside them. A cub is small enough to carry.
6. Tool logic. Both hands where the tool needs them.

`result` is `pass` or `fail`. A failure names the body part and the fix in `note`. A failed panel is redrawn before release.

## 7. Where it runs

- `body_check.py` reads `poses/issue-NN.json`, the script and the scenes. It refuses: a missing panel, a panel with no figure when the script puts a person in it, a posture outside the list, a joint outside the limits, a grip or carry without a hand that supports it, an action against pain or fatigue, or a result that is not pass with a reviewer and a date.
- `body_check.py --sheet issue-01` prints the pose record for each panel beside the panel file path, so the eye review is done against the declared pose and never from memory.
- It joins the print pack next to `cinematic_check.py` and `scene_engine.py`, so the gate count stays the same.
- `book_rehearsal.py --break body`: bend a knee sideways and prove the check refuses it.
