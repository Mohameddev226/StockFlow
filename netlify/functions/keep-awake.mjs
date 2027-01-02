// Render's free server sleeps after 15 minutes without a visit and then needs
// about a minute to start. Netlify runs this on the published site, often enough
// that one missed visit doesn't matter.

export const config = { schedule: "*/7 * * * *" };

export default async () => {
  // Django answers its own address with a short redirect, without the database.
  const response = await fetch(process.env.RENDER_URL, {
    redirect: "manual",
    signal: AbortSignal.timeout(20_000),
  });
  console.log(`The server answered ${response.status}.`);
};
