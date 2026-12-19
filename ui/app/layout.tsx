import './styles.css';
export const metadata={title:'SpindleSense — Live spindle diagnostics'};
export default function Layout({children}:{children:React.ReactNode}){
  return <html lang="en"><body id="overview">{children}</body></html>
}
