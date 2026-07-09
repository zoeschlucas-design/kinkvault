import "@/App.css";
import { BrowserRouter, Routes, Route, useLocation } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider } from "@/context/AuthContext";
import AgeGate from "@/components/AgeGate";
import HubChrome from "@/components/HubChrome";
import ProtectedRoute from "@/components/ProtectedRoute";
import OrbitalHub from "@/pages/OrbitalHub";
import Explore from "@/pages/Explore";
import MediaDetail from "@/pages/MediaDetail";
import Upload from "@/pages/Upload";
import ImportUrl from "@/pages/ImportUrl";
import Profile from "@/pages/Profile";
import Auth from "@/pages/Auth";
import Admin from "@/pages/Admin";
import Chat from "@/pages/Chat";
import OAuthCallback from "@/pages/OAuthCallback";

function Chrome() {
  const loc = useLocation();
  if (loc.pathname === "/") return null;
  return <HubChrome />;
}

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AgeGate />
        <Toaster theme="dark" position="bottom-right" toastOptions={{ style: { background: "#111", border: "1px solid #222", color: "#ededed", borderRadius: 0 } }} />
        <Chrome />
        <Routes>
          <Route path="/" element={<OrbitalHub />} />
          <Route path="/explore" element={<Explore />} />
          <Route path="/media/:id" element={<MediaDetail />} />
          <Route path="/u/:username" element={<Profile />} />
          <Route path="/login" element={<Auth mode="login" />} />
          <Route path="/register" element={<Auth mode="register" />} />
          <Route path="/auth/callback" element={<OAuthCallback />} />
          <Route path="/upload" element={<ProtectedRoute><Upload /></ProtectedRoute>} />
          <Route path="/import" element={<ProtectedRoute><ImportUrl /></ProtectedRoute>} />
          <Route path="/import-x" element={<ProtectedRoute><ImportUrl /></ProtectedRoute>} />
          <Route path="/chat" element={<ProtectedRoute><Chat /></ProtectedRoute>} />
          <Route path="/chat/:id" element={<ProtectedRoute><Chat /></ProtectedRoute>} />
          <Route path="/admin" element={<ProtectedRoute staffOnly><Admin /></ProtectedRoute>} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
