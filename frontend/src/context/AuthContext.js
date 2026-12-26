import { createContext, useContext, useEffect, useRef, useState } from "react";
import api from "../lib/api";

const AuthContext = createContext(null);

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [loading, setLoading] = useState(true);

  const generation = useRef(0);
  const [unavailable, setUnavailable] = useState(false);

  const refresh = async () => {
    const id = ++generation.current;
    setUnavailable(false);
    try {
      const { data } = await api.get("/auth/me");
      if (id === generation.current) setUser(data.user);
    } catch (error) {
      if (id !== generation.current) return;
      if (error.response?.status === 401) setUser(null);
      else setUnavailable(true);
    } finally {
      if (id === generation.current) setLoading(false);
    }
  };

  useEffect(() => {
    refresh();
  }, []);

  const login = async (email, password) => {
    const { data } = await api.post("/auth/login", { email, password });
    generation.current++;
    setUnavailable(false);
    setLoading(false);
    localStorage.setItem("kv_token", data.token);
    setUser(data.user);
    return data.user;
  };

  const register = async (email, password, username) => {
    const { data } = await api.post("/auth/register", { email, password, username });
    generation.current++;
    setUnavailable(false);
    setLoading(false);
    localStorage.setItem("kv_token", data.token);
    setUser(data.user);
    return data.user;
  };

  const logout = async () => {
    try { await api.post("/auth/logout"); } catch {}
    generation.current++;
    setUnavailable(false);
    setLoading(false);
    localStorage.removeItem("kv_token");
    setUser(null);
  };

  if (unavailable && !user) {
    return <main role="alert" className="p-8 text-center">
      <p>We couldn’t check your session.</p>
      <button className="underline" onClick={() => window.location.reload()}>Try again</button>
    </main>;
  }

  return (
    <AuthContext.Provider value={{ user, setUser, loading, login, register, logout, refresh }}>
      {unavailable && <div role="alert">Session check failed. <button onClick={refresh}>Retry</button></div>}
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => useContext(AuthContext);
