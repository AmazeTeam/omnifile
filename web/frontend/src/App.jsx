import { Nav } from "@/sections/Nav";
import { Hero } from "@/sections/Hero";
import { Showcase } from "@/sections/Showcase";
import { Problem } from "@/sections/Problem";
import { Features } from "@/sections/Features";
import { HowItWorks } from "@/sections/HowItWorks";
import { Technology } from "@/sections/Technology";
import { Why } from "@/sections/Why";
import { FinalCTA } from "@/sections/FinalCTA";
import { Footer } from "@/sections/Footer";

export default function App() {
  return (
    <>
      <a
        href="#product"
        className="sr-only rounded-[var(--radius-md)] bg-primary px-4 py-2 text-primary-foreground focus:not-sr-only focus:absolute focus:top-3 focus:left-3 focus:z-[60]"
      >
        Skip to content
      </a>

      <Nav />
      <main>
        <Hero />
        <Showcase />
        <Problem />
        <Features />
        <HowItWorks />
        <Technology />
        <Why />
        <FinalCTA />
      </main>
      <Footer />
    </>
  );
}
