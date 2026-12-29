import { createRoot } from 'react-dom/client';
import App from './App';
import { demoSource, liveSource } from './api';
import './styles.css';

const source = import.meta.env.VITE_DEMO === 'true' ? demoSource() : liveSource();
createRoot(document.getElementById('root')!).render(<App source={source} />);
