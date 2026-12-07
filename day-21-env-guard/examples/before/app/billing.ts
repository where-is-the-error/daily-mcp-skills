export const stripeKey = process.env.NEXT_PUBLIC_STRIPE_SECRET_KEY ?? "";
export const region = process.env.SHOP_REGION || "ap-northeast-2";
const secret = "sk_live_51H8xQ2abcd";
console.log(stripeKey.length, secret.length);
