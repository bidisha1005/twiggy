import type { Allergen, City, Diet, PersonaId } from './types';

export const CITIES: City[] = [
  'Bengaluru',
  'Chennai',
  'Delhi',
  'Hyderabad',
  'Mumbai',
  'Pune',
];

export const CITY_CENTROIDS: Record<City, { lat: number; lng: number }> = {
  Bengaluru: { lat: 12.9716, lng: 77.5946 },
  Chennai: { lat: 13.0827, lng: 80.2707 },
  Delhi: { lat: 28.6139, lng: 77.209 },
  Hyderabad: { lat: 17.385, lng: 78.4867 },
  Mumbai: { lat: 19.076, lng: 72.8777 },
  Pune: { lat: 18.5204, lng: 73.8567 },
};

export const DIETS: { value: Diet; label: string; description: string }[] = [
  { value: 'veg', label: 'Veg', description: 'Vegetarian dishes only' },
  { value: 'jain', label: 'Jain', description: 'Vegetarian and Jain-friendly' },
  { value: 'eggetarian', label: 'Eggetarian', description: 'Veg and egg dishes' },
  { value: 'nonveg', label: 'Non-veg', description: 'All dish types' },
];

export const ALLERGENS: { value: Allergen; label: string }[] = [
  { value: 'peanut', label: 'Peanut' },
  { value: 'tree_nut', label: 'Tree nut' },
  { value: 'dairy', label: 'Dairy' },
  { value: 'gluten', label: 'Gluten' },
  { value: 'soy', label: 'Soy' },
  { value: 'egg', label: 'Egg' },
  { value: 'shellfish', label: 'Shellfish' },
];

export interface PersonaDef {
  id: PersonaId;
  name: string;
  city: City;
  diet: Diet;
  allergens: Allergen[];
  budget: number;
  starter: string;
  summary: string;
  initials: string;
  accent: string;
}

export const PERSONAS: PersonaDef[] = [
  {
    id: 'ananya',
    name: 'Ananya',
    city: 'Bengaluru',
    diet: 'veg',
    allergens: ['peanut'],
    budget: 300,
    starter: 'Something spicy under ₹300',
    summary: 'Bengaluru · Veg · Peanut allergy · ₹300',
    initials: 'A',
    accent: 'bg-emerald-700 text-white',
  },
  {
    id: 'rahul',
    name: 'Rahul',
    city: 'Chennai',
    diet: 'nonveg',
    allergens: ['shellfish'],
    budget: 500,
    starter: 'I want prawn curry',
    summary: 'Chennai · Non-veg · Shellfish allergy · ₹500',
    initials: 'R',
    accent: 'bg-sky-700 text-white',
  },
  {
    id: 'priya',
    name: 'Priya',
    city: 'Mumbai',
    diet: 'jain',
    allergens: ['gluten'],
    budget: 400,
    starter: 'Find me a Jain lunch',
    summary: 'Mumbai · Jain · Gluten allergy · ₹400',
    initials: 'P',
    accent: 'bg-purple-700 text-white',
  },
];

export const STARTER_CHIPS: { label: string; prompt: string }[] = [
  { label: 'Spicy', prompt: 'Show me something spicy' },
  { label: 'Under 30 min', prompt: 'Quick meal under 30 min' },
  { label: 'Under my budget', prompt: 'Meals comfortably under my budget' },
  { label: 'Surprise me', prompt: 'Surprise me with a top-rated dish' },
];

export const CUISINES: string[] = [
  'Biryani',
  'Chinese',
  'Desserts',
  'Healthy',
  'North Indian',
  'Seafood',
  'South Indian',
  'Street Food',
];

export const CONTEXTUAL_QUICK_REPLIES: { label: string; prompt: string }[] = [
  { label: 'More', prompt: 'Show me more options' },
  { label: 'Cheaper', prompt: 'Show cheaper options' },
  { label: 'Faster', prompt: 'Show faster options' },
  { label: 'Less spicy', prompt: 'Show less spicy options' },
];

export const ROTATING_PLACEHOLDERS_DEFAULT = [
  'Try: "Spicy South Indian under ₹300"',
  'Try: "Quick meal under 30 min"',
  'Try: "High-rated biryani near me"',
  'Try: "Something comforting and mild"',
];

export const SPICE_LABELS: Record<number, string> = {
  0: 'No spice',
  1: 'Very mild',
  2: 'Mild',
  3: 'Medium',
  4: 'Spicy',
  5: 'Fiery',
};

export const ORDER_STEPS: { status: string; label: string; seconds: number }[] = [
  { status: 'PLACED', label: 'Placed', seconds: 0 },
  { status: 'ACCEPTED', label: 'Accepted', seconds: 10 },
  { status: 'PREPARING', label: 'Preparing', seconds: 20 },
  { status: 'OUT_FOR_DELIVERY', label: 'Out for delivery', seconds: 40 },
  { status: 'DELIVERED', label: 'Delivered', seconds: 60 },
];

export function formatRupees(amount: number): string {
  return `₹${Math.round(amount).toLocaleString('en-IN')}`;
}

export function dietLabel(diet: string): string {
  switch (diet.toLowerCase()) {
    case 'veg':
      return 'Veg';
    case 'jain':
      return 'Jain';
    case 'eggetarian':
    case 'egg':
      return 'Egg';
    case 'nonveg':
      return 'Non-veg';
    default:
      return diet;
  }
}

export function allergenLabel(allergen: string): string {
  const found = ALLERGENS.find((a) => a.value === allergen);
  return found ? found.label : allergen.replace(/_/g, ' ');
}
