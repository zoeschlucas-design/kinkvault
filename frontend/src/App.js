import "@/App.css";
import { BrowserRouter, Routes, Route } from "react-router-dom";
import { Toaster } from "sonner";
import { AuthProvider } from "@/context/AuthContext";
import AgeGate from "@/components/AgeGate";
import Navbar from "@/components/Navbar";
import ProtectedRoute from "@/components/ProtectedRoute";
import Explore from "@/pages/Explore";
import MediaDetail from "@/pages/MediaDetail";
import Upload from "@/pages/Upload";
import Profile from "@/pages/Profile";
import Auth from "@/pages/Auth";
import Admin from "@/pages/Admin";
import OAuthCallback from "@/pages/OAuthCallback";

function App() {
  return (
    <AuthProvider>
      <BrowserRouter>
        <AgeGate />
        <Toaster theme="dark" position="bottom-right" toastOptions={{ style: { background: "#111", border: "1px solid #222", color: "#ededed", borderRadius: 0 } }} />
        <Navbar />
        <Routes>
          <Route path="/" element={<Explore />} />
          <Route path="/media/:id" element={<MediaDetail />} />
          <Route path="/u/:username" element={<Profile />} />
          <Route path="/login" element={<Auth mode="login" />} />
          <Route path="/register" element={<Auth mode="register" />} />
          <Route path="/auth/callback" element={<OAuthCallback />} />
          <Route path="/upload" element={<ProtectedRoute><Upload /></ProtectedRoute>} />
          <Route path="/admin" element={<ProtectedRoute adminOnly><Admin /></ProtectedRoute>} />
        </Routes>
      </BrowserRouter>
    </AuthProvider>
  );
}

export default App;
