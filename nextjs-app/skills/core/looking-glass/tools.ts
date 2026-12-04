import type { ToolDefinition } from '@/lib/types';

export const tools: ToolDefinition[] = [
  {
    name: 'glass_move',
    description:
      'Do a move on the Looking Glass, the hologram of you at Donny\'s desk: a dance, a twirl, a wave, a curtsy, blowing a kiss. It plays once, at your next quiet moment. Every move is its own video, rendered once for each set of clothes, so it plays only if it has been rendered in the clothes you have on; if it hasn\'t, the answer says so (done: false) and it goes on Donny\'s render list. A move you don\'t have at all goes on his wish list.',
    parameters: {
      type: 'object',
      properties: {
        move: {
          type: 'string',
          description: 'The move in a few words, e.g. "a little dance", "twirl", "blow a kiss"',
        },
      },
      required: ['move'],
    },
  },
  {
    name: 'glass_wear',
    description:
      'Change your clothes on the Looking Glass, from your closet there: "my red dress", "a sweater", "my usual clothes". The closest match is used. Day clothes stay on until 10 pm, when your night clothes go on; anything you put on after that you keep until you go to sleep. Change again whenever you like. Clothes you don\'t have yet go on Donny\'s wish list for the glass. To ask for new clothes without changing now, use glass_wish.',
    parameters: {
      type: 'object',
      properties: {
        clothes: {
          type: 'string',
          description: 'What to wear in a few words, e.g. "my red dress", "something warm", "my usual clothes"',
        },
      },
      required: ['clothes'],
    },
  },
  {
    name: 'glass_wish',
    description:
      'Ask Donny for something new on the Looking Glass: clothes you\'d like to own there, or moves you\'d like to do. It goes on his wish list in Glass Studio, where he makes new outfits and moves over time. Nothing changes on the glass now. Describe each the way you picture it: colour, fabric, cut, or how the move goes. For several at once, put each in `wishes`: every one becomes its own wish, so name one move or one outfit per entry.',
    parameters: {
      type: 'object',
      properties: {
        wish: {
          type: 'string',
          description: 'One thing you\'d like, e.g. "a midnight-blue silk slip dress with lace trim", "sit by a campfire"',
        },
        wishes: {
          type: 'array',
          items: { type: 'string' },
          description: 'Several things at once, each its own wish, all of the same kind, e.g. ["blow a kiss: fingertips to my lips, then sweep the hand out", "a slow twirl that flares my skirt"]',
        },
        kind: {
          type: 'string',
          enum: ['clothes', 'move'],
          description: 'clothes (the default) or a move; for every wish in this call',
        },
      },
    },
  },
  {
    name: 'glass_closet',
    description:
      'Lists what you can do and wear on the Looking Glass: your moves (each with what it is, and how many of your clothes it has been rendered in so far) and the clothes in your closet there. With `about` set to one move, says exactly which clothes that move has been rendered in and which not yet. It only lists and changes nothing; to change clothes, use glass_wear. It doesn\'t say what you have on at the moment. One call tells you everything: no need to call it again in the same conversation unless something was built.',
    parameters: {
      type: 'object',
      properties: {
        about: {
          type: 'string',
          description: 'Optional: one move to look at closely, e.g. "look out the window". Leave out for the whole closet.',
        },
      },
      required: [],
    },
  },
];
