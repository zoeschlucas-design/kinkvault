import { Link } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import PrivacySettings from "../components/PrivacySettings";

export default function Settings() {
  const { user } = useAuth();
  return (
    <div className="max-w-3xl mx-auto px-4 py-6 sm:py-10 space-y-6" data-testid="settings-page">
      <div>
        <h1 className="font-heading text-3xl text-white">Settings</h1>
        {user && <p className="text-sm text-[#9CA3AF] mt-1">Signed in as <Link to={"/u/" + user.username} className="underline">@{user.username}</Link></p>}
      </div>
      <PrivacySettings />
    </div>
  );
}
