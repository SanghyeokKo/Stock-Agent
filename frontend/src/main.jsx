import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "./index.css";
import AppLayout from "./components/AppLayout.jsx";
import DashboardPage from "./pages/DashboardPage.jsx";
import TradingPage from "./pages/TradingPage.jsx";
import StockPage from "./pages/StockPage.jsx";
import ChatPage from "./pages/ChatPage.jsx";
import LabPage from "./pages/LabPage.jsx";

const queryClient = new QueryClient({
  defaultOptions: { queries: { refetchInterval: 15000, staleTime: 10000 } },
});

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="/" element={<DashboardPage />} />
            <Route path="/stocks" element={<StockPage />} />
            <Route path="/trading" element={<TradingPage />} />
            <Route path="/lab" element={<LabPage />} />
            <Route path="/chat" element={<ChatPage />} />
            <Route path="*" element={<Navigate to="/" />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  </React.StrictMode>
);
