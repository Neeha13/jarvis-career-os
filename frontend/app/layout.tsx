import './globals.css';
import {IBM_Plex_Mono,Rajdhani,Space_Grotesk} from 'next/font/google';
const sans=Space_Grotesk({subsets:['latin'],weight:['400','500','600','700'],variable:'--font-sans'});
const hud=Rajdhani({subsets:['latin'],weight:['500','600','700'],variable:'--font-hud'});
const mono=IBM_Plex_Mono({subsets:['latin'],weight:['400','500'],variable:'--font-mono'});
export const metadata={title:'JARVIS · Career assistant',description:'A voice-first assistant for your job search'};
export default function RootLayout({children}:{children:React.ReactNode}){return <html lang="en" className={`${sans.variable} ${mono.variable} ${hud.variable}`}><body>{children}</body></html>}
