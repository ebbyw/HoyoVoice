const story = {
  "clips": {
    "test": {
      "text": "This is the narrator. Can you hear me clearly?",
      "voice": "bm_george"
    },
    "mira": {
      "text": "Mira. The fog is rolling in. Can you light the beacon before the last ferry arrives?",
      "voice": "af_bella"
    },
    "mira-plain": {
      "text": "The fog is rolling in. Can you light the beacon before the last ferry arrives?",
      "voice": "af_bella"
    },
    "mira-screen": {
      "text": "Mira. The fog is rolling in. Can you light the beacon before the last ferry arrives?",
      "voice": "bm_george"
    },
    "choices": {
      "text": "3 choices. Option 1, Where is the key? … Option 2, I'll climb the tower. … Option 3, Is there another way?",
      "voice": "af_heart"
    },
    "choices-plain": {
      "text": "Where is the key? … I'll climb the tower. … Is there another way?",
      "voice": "af_heart"
    },
    "choices-screen": {
      "text": "Where is the key? I'll climb the tower. Is there another way? Mira. The fog is rolling in. Can you light the beacon before the last ferry arrives?",
      "voice": "bm_george"
    },
    "find": {
      "text": "Quest. The Last Ferry. Find the brass key",
      "voice": "bm_george"
    },
    "find-screen": {
      "text": "The Last Ferry. Find the brass key. Press to navigate.",
      "voice": "bm_george"
    },
    "chest": {
      "text": "Interaction. Open the chest",
      "voice": "bm_george"
    },
    "chest-screen": {
      "text": "Open the chest. Open chat.",
      "voice": "bm_george"
    },
    "key": {
      "text": "Brass Key",
      "voice": "bm_george"
    },
    "description": {
      "text": "The key is cold and worn. It fits the lantern room.",
      "voice": "bm_george"
    },
    "key-screen": {
      "text": "Quest Inventory capacity 30 of 200. Brass Key. Quest Item. The key is cold and worn. It fits the lantern room. Leave.",
      "voice": "bm_george"
    },
    "light": {
      "text": "Quest. The Last Ferry. Light the beacon",
      "voice": "bm_george"
    },
    "light-screen": {
      "text": "The Last Ferry. Light the beacon. Press to navigate.",
      "voice": "bm_george"
    },
    "beacon": {
      "text": "Interaction. Light the beacon",
      "voice": "bm_george"
    },
    "beacon-screen": {
      "text": "Light the beacon. Open chat.",
      "voice": "bm_george"
    },
    "finn": {
      "text": "Finn. We saw your light all the way across the bay. Everyone's home.",
      "voice": "am_michael"
    },
    "finn-plain": {
      "text": "We saw your light all the way across the bay. Everyone's home.",
      "voice": "am_michael"
    },
    "finn-screen": {
      "text": "Finn. We saw your light all the way across the bay. Everyone's home.",
      "voice": "bm_george"
    }
  },
  "scenes": [
    {
      "title": "Dialogue",
      "parts": [
        {
          "feature": "speaker_names",
          "clip": "mira",
          "plain": "mira-plain"
        }
      ],
      "story": true,
      "screen": "mira-screen"
    },
    {
      "title": "Dialogue choices",
      "parts": [
        {
          "feature": "number_choices",
          "clip": "choices",
          "plain": "choices-plain"
        }
      ],
      "story": true,
      "screen": "choices-screen"
    },
    {
      "title": "Quest objective",
      "parts": [
        {
          "feature": "tracked_objectives",
          "clip": "find"
        }
      ],
      "story": false,
      "screen": "find-screen"
    },
    {
      "title": "Interaction prompt",
      "parts": [
        {
          "feature": "interaction_prompts",
          "clip": "chest"
        }
      ],
      "story": false,
      "screen": "chest-screen"
    },
    {
      "title": "Inventory",
      "parts": [
        {
          "feature": "highlighted_items",
          "clip": "key"
        },
        {
          "feature": "item_descriptions",
          "clip": "description"
        }
      ],
      "story": false,
      "screen": "key-screen"
    },
    {
      "title": "Quest objective",
      "parts": [
        {
          "feature": "tracked_objectives",
          "clip": "light"
        }
      ],
      "story": false,
      "screen": "light-screen"
    },
    {
      "title": "Interaction prompt",
      "parts": [
        {
          "feature": "interaction_prompts",
          "clip": "beacon"
        }
      ],
      "story": false,
      "screen": "beacon-screen"
    },
    {
      "title": "Dialogue",
      "parts": [
        {
          "feature": "speaker_names",
          "clip": "finn",
          "plain": "finn-plain"
        }
      ],
      "story": true,
      "screen": "finn-screen"
    }
  ]
};
